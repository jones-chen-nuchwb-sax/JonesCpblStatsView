# CPBL 進階數據 API

從中華職棒大聯盟官網取得 1990–2026 一軍例行賽全隊全員的打擊與投球原始數據，存進 SQLite，
以純函式計算進階數據（OPS+、FIP 等），並透過 FastAPI 與一頁式前端提供逐季查詢與排行榜。

**線上展示**：https://jones-chen-nuchwb-sax.github.io/JonesCpblStatsView/ （GitHub Pages 靜態版，說明見第 5 節）

> 本專案僅供個人學習研究使用，非營利。數據版權屬中華職棒大聯盟所有。

## 1. 專案動機

從 2011 年開始追中職與 MLB 的官方數據，2014 年開始玩 OOTP，
十幾年來一直喜歡看棒球數據，看別人整理好的表格，討論別人算好的指標。

也喜歡研究單季單一球隊投打的平衡表現，故基本的OPS+以及ERA+，
都是我很常會上網找來看的數據，像是最喜歡考古2009興農牛(全太危險打線)。

一直想知道，如果自己從頭接一次會是什麼樣子：資料從哪裡來、
怎麼存才不會算錯、進階指標的每一個係數背後在處理什麼問題。

所以做了這個專案。從官網抓原始累積數據開始，自己設計資料表、
自己算進階數據、自己跟官網交叉驗證，最後包成 API 跟查詢頁面，
更能夠用隨時隨地滿足我自己想看的內容。

## 2. 架構

```mermaid
flowchart LR
    A[CPBL 官網<br/>全記錄查詢 / 團隊成績 / 球員列表] -->|scraper.py<br/>requests + BeautifulSoup| B[data/raw/*.csv<br/>原始資料備份]
    B -->|load.py<br/>upsert| C[(cpbl.db<br/>SQLite)]
    C --> D[api.py<br/>FastAPI]
    E[metrics.py<br/>進階數據純函式] --> D
    F[similar.py<br/>z-score + 最近鄰] --> D
    D -->|JSON| G[index.html<br/>原生 JS fetch]
    C -->|export_static.py| H[site-data/*.json<br/>預先算好的靜態資料]
    H -->|GitHub Pages| G
```

| 檔案 | 職責 |
|---|---|
| `scraper.py` | 抓取官網頁面，解析表格，輸出 CSV（不碰資料庫） |
| `load.py` | 讀 CSV，以「球員＋球季」為 key upsert 進資料庫（可重複執行） |
| `db.py` | SQLAlchemy 資料表定義 |
| `metrics.py` | 進階數據計算，純函式、不碰資料庫 |
| `similar.py` | 相似球員計算（選配功能） |
| `validate.py` | 逐季比對本專案算出的規定球員與官網名單 |
| `export_static.py` | 把 API 的回傳內容預先算好，匯出成 `site-data/*.json`，供 GitHub Pages 使用 |
| `api.py` | FastAPI 端點，查詢時即時計算進階數據 |
| `index.html` | 前端頁面，由 API 的 `/` 提供 |
| `tests/` | pytest 單元測試 |
| `docs/scraping.md` | 取數設計說明：方法、原理、驗證與已知限制 |

抓取與入庫拆成兩支腳本：網路請求只在 `scraper.py` 發生，CSV 是中間的備份。
調整資料表或載入邏輯時只要重跑 `load.py`，不必再對官網發請求。

## 3. 資料表設計

| 資料表 | 主鍵 | 欄位 |
|---|---|---|
| `players` | `player_id`（官網 acnt） | name, team, position |
| `batting_season` | `player_id` + `season` | team, G, PA, AB, H, 2B, 3B, HR, BB, HBP, SO, SF, SB |
| `pitching_season` | `player_id` + `season` | team, G, GS, IP_outs, H, ER, HR, BB, HBP, SO, BF, W, L, SV |
| `team_season` | `season` + `team` | G（球隊出賽數） |

`batting_season`、`pitching_season` 的 `player_id` 皆為參照 `players` 的外鍵。

**為什麼這樣切**

- `players` 只描述「這個人是誰」，與成績無關。打者表、投手表都參照它，姓名或球隊只需存一處。
- 打擊與投球是兩組完全不同的累積數據。合成一張寬表的話，投手會有一整排空的打擊欄位，打者反之；
  分開存則每一欄對每一列都有意義。
- 主鍵是 `(player_id, season)`：同一球員同一球季只有一列，重複執行載入時做 upsert 而不會重複。
  `player_id` 使用官網的球員代碼（`acnt`），不會因同名而混淆。
- 球隊記在每季成績列（`team`），因為球員會轉隊；`players.team` 只是「最近一季所屬球隊」，方便列表篩選。
  球隊名稱照官網當年的寫法（例如「兄弟」「Lamigo」「三商」），不自行改名。
  季中轉隊的球員，該季數據加總，球隊取打席（投手為面對打者）較多的一隊。

**只存原始累積數，進階數據不入庫**

AVG、ERA、FIP 都是累積數的函數。存進資料庫只會多出「原始數字改了、比率沒跟著改」的不一致風險；
FIP 還依賴全聯盟加總，任何一位投手的數據更新都會改變所有人的 FIP。因此一律由 `metrics.py` 在查詢時即時計算。

**投球局數存成出局數**

官網的「50.2 局」代表 50 又 2/3 局，不是十進位小數。存成浮點數會讓加總與 ERA 計算出錯，
所以存成整數出局數 `IP_outs`（50.2 局 = 152），需要時再換算。

**第四張表 `team_season`：球隊出賽數**

原本規劃三張表。逐季驗證規定名單時發現，官網的門檻是以**球員所屬球隊**的出賽數計算，
而同一季各隊出賽數可能不同（例：1999 年各隊 91–94 場）。

球隊出賽數由「該隊投手先發數加總」得出，因為每場比賽每隊恰有一位先發投手。但它無法從 `pitching_season` 推回來：
季中轉隊的投手在該表合併成一列，先發數會全部算到同一隊。例如 1991 年將生在三商先發 2 場、在兄弟先發 4 場，
合併後兩隊出賽數就變成 94、86 場，實際上都是 90 場。因此在合併前由原始資料算好，另外存成 `team_season`。
它和其他欄位一樣是原始累積數，不是進階數據。

**守備位置**

取自官網「球員列表」頁。該頁只列出目前的一軍登錄名單，名單外的球員（季中下放、受傷等）
有投球成績者標「投手」，其餘標「-」（官網未提供，不自行推測）。

## 4. 進階數據公式

符號：PA 打席、AB 打數、H 安打、2B/3B/HR 二壘安打/三壘安打/全壘打、BB 四壞球（含故意四壞）、
HBP 觸身球、SO 三振、SF 高飛犧牲打、IP 投球局數、ER 自責分、BF 面對打者數。

### 打者

| 指標 | 公式 |
|---|---|
| AVG 打擊率 | H / AB |
| OBP 上壘率 | (H + BB + HBP) / (AB + BB + HBP + SF) |
| SLG 長打率 | 壘打數 / AB，壘打數 = 1B + 2×2B + 3×3B + 4×HR |
| OPS | OBP + SLG |
| ISO 純長打率 | SLG − AVG |
| BB% | BB / PA |
| K% | SO / PA |
| BABIP | (H − HR) / (AB − SO − HR + SF) |
| OPS+ | 100 × (OBP / 聯盟OBP + SLG / 聯盟SLG − 1)，聯盟值由當季全聯盟打者加總計算 |

OPS+ 以 100 為聯盟平均，120 代表比平均好 20%。**本專案的 OPS+ 未做球場校正**（官網沒有公開球場因子），
與官網公布的 OPS+ 比對結果見下方。

### 投手

| 指標 | 公式 |
|---|---|
| ERA 防禦率 | 9 × ER / IP |
| ERA+ | 100 × 聯盟ERA / 球員ERA，聯盟 ERA 由當季全聯盟投手加總計算；100 為聯盟平均，越高越好 |
| WHIP | (BB + H) / IP |
| K/9 | 9 × SO / IP |
| BB/9 | 9 × BB / IP |
| K/BB | SO / BB |
| BABIP（被打） | (H − HR) / (BF − SO − BB − HBP − HR) |
| FIP | (13×HR + 3×(BB+HBP) − 2×SO) / IP + cFIP |

**FIP 常數 cFIP** 由當季全聯盟投手數據加總計算，不寫死：

```
cFIP = 聯盟ERA − (13×聯盟HR + 3×(聯盟BB + 聯盟HBP) − 2×聯盟SO) / 聯盟IP
```

這個常數讓「整個聯盟當成一位投手」時 FIP 恰好等於聯盟 ERA，FIP 才能和 ERA 放在同一尺度比較。

**與官網公布值的交叉驗證**

- 陳傑憲的 AVG .322、OBP .403、SLG .412、K% 9.79%、BABIP .346 與官網一致。
- 蔣銲的 ERA 1.49、WHIP 0.98、K/9 9.18，以及本專案自行算出 cFIP 後得到的 **FIP 2.246**，都與官網一致。

**與官網的已知差異**

- BB%：官網扣掉故意四壞（陳傑憲官網 11.38%），本專案用 BB 全數（12.4%）。
- 投手 BABIP：官網投手資料沒有「被打數」與「犧飛」，本專案以面對打者數近似場內球數
  （蔣銲本專案 .244，官網 .246）。
- ERA+：與官網公布值比對 1990–2026 共 496 位規定投手，**全部一致**
  （最大差 0.005，來自官網只公布到小數第 2 位）。可見官網的 ERA+ 同樣未做球場校正。
- OPS+：本專案未做球場校正。與官網公布值比對 1990–2026 共 922 位規定打者，**全部相差 2 以內**，
  80% 相差 1 以內，平均低 0.63。

### 規定打席與規定投球局數

依中職規定：規定打席 = 球隊出賽數 × 3.1，規定投球局數 = 球隊出賽數 × 1.0。
球隊出賽數取自 `team_season`（見上方），例如 2026 年每隊 120 場 → 372 打席、120 局；
1990 年每隊 90 場 → 279 打席、90 局。各年賽程不同（90、96、100、105、120 場…），一律逐季、逐隊計算，不寫死。

`python validate.py` 會逐季、逐人比對本專案算出的規定打者／規定投手與官網「全記錄查詢」的名單：
**1990–2026 共 37 季、74 份名單（規定打者、規定投手各一份），逐人比對全部與官網一致。**

驗證過程中發現並修正了兩個問題：
1. 原本用聯盟平均出賽數算門檻，1999 年會漏掉一位官網認定的規定投手（馬來寶，正是當年防禦率第一名）
   → 改用球員所屬球隊的出賽數。
2. 季中轉隊投手的先發數合併後，會讓兩隊出賽數一多一少（1991 年）→ 新增 `team_season` 表。

### 相似球員（選配）

`GET /players/{id}/similar`：將打者的 AVG、OBP、SLG、ISO、BB%、K%、BABIP
（或投手的 ERA、FIP、WHIP、K/9、BB/9、BABIP）做 z-score 標準化後組成向量，以歐氏距離找最近鄰。

- OPS = OBP + SLG，放進去等於重複計權，所以不納入。
- 比較對象只取 PA ≥ 100 或 IP ≥ 30 的球員，避免小樣本的極端比率干擾結果。

## 5. 安裝與執行

需要 Python 3.11 以上。

```bash
python -m venv .venv
.venv\Scripts\activate          # macOS / Linux：source .venv/bin/activate
pip install -r requirements.txt

python scraper.py --start 1990 --end 2026   # 抓取官網 → data/raw/*.csv（見下方說明）
python load.py                  # 所有已抓取的球季 → cpbl.db（可重複執行）
python validate.py              # 比對規定球員名單與官網是否一致
pytest                          # 單元測試
uvicorn api:app                 # 啟動服務
```

- 前端：http://127.0.0.1:8000/（頁面由 FastAPI 提供；請勿用 VS Code Live Server 或直接開啟 `index.html`，否則呼叫不到 API）
- API 文件：http://127.0.0.1:8000/docs

### GitHub Pages 靜態版

GitHub Pages 只能提供靜態檔案，無法執行 FastAPI。因此用 `export_static.py` 把 API 會回傳的內容事先算好，
匯出成 `site-data/*.json`（約 2,200 個檔案、5 MB）一起放進 repo。`index.html` 會自動判斷要用哪一種：

- **API 模式**：由 `uvicorn api:app` 提供頁面時，`/seasons` 回傳 JSON，直接呼叫 API。
- **靜態模式**：在 GitHub Pages 上 `/seasons` 不存在，就改讀 `site-data/`，排行榜的篩選與排序在瀏覽器完成。

靜態檔的進階數據直接使用 `api.py` 的 `SeasonContext` 計算，和 API 出自同一套邏輯。
抽查 42 位球員、64 種排行榜組合，兩種模式的結果完全一致。資料更新後重新執行 `python export_static.py`，再 commit `site-data/`。

關於抓取：
- 單抓一季（`python scraper.py --year 2026`）約 25 個請求、1~2 分鐘。全部 37 季約 480 個請求，約 20 分鐘。
- 已抓過的球季會自動跳過；中途中斷時直接重跑即可續抓，不會重複發請求（`--force` 強制重抓）。
- 資料表結構變更後，請先刪除 `cpbl.db` 再執行 `load.py`。

### API

| 端點 | 說明 |
|---|---|
| `GET /seasons` | 球季列表，含球隊數與每隊出賽數 |
| `GET /players?season=&team=&position=` | 球員列表；指定球季時以該季所屬球隊篩選 |
| `GET /players/{player_id}?season=` | 各球季原始數據＋即時計算的進階數據，打擊與投球分開；省略 season 回傳整個生涯 |
| `GET /leaderboard?stat=OPS%2B&season=1995&limit=10&qualified=true` | 排行榜；省略 season 為最近一季；投手 BABIP 需加 `group=pitching` |
| `GET /players/{player_id}/similar?season=&limit=5` | 同球季成績最相似的球員 |

範例：`/leaderboard?stat=FIP&limit=3`

```json
{"season": 2026, "stat": "FIP", "group": "pitching", "qualified": true, "team_games": 120.0, "qualified_threshold": 120.0,
 "results": [{"player_id": "0000007779", "name": "蔣銲", "team": "味全龍", "position": "投手",
              "IP": "133.1", "value": 2.246063968668407, "rank": 1}, ...]}
```

## 6. 資料來源與合規說明

**資料來源**：[中華職棒大聯盟全球資訊網](https://www.cpbl.com.tw/)公開頁面，1990–2026 一軍例行賽。

- 全記錄查詢：`https://www.cpbl.com.tw/stats/recordall`（每季有哪些球隊、官網規定球員名單）
- 團隊成績：`https://www.cpbl.com.tw/team/teamscore?ClubNo={球隊代碼}`（全隊出賽球員的打擊與投球累積數據）
- 球員列表：`https://www.cpbl.com.tw/team?ClubNo={球隊代碼}`（現役球員守備位置）

**取得方式**（完整的方法、原理與驗證方式見 [docs/scraping.md](docs/scraping.md)）

- 頁面是伺服器端渲染的 HTML，用 requests + BeautifulSoup 解析，不使用 Selenium。
- 切換打擊、投球成績時，送出頁面上原有的查詢表單（含頁面提供的表單 token），與瀏覽器按「查詢」相同。
- 解析時以表頭文字對應欄位，而不是用欄位順序；官網改版缺欄位時會直接報錯，不會默默抓錯資料。
- 官網查詢某隊不存在的年份時不會報錯，而是悄悄回傳當年度資料。腳本會比對回應頁面中的實際年份，
  不符即跳過，避免把 2026 年的數據誤存成 2010 年。

**robots.txt 確認結果**

`https://www.cpbl.com.tw/robots.txt` 不存在（伺服器回傳「抱歉！找不到網頁」的錯誤頁），網站沒有宣告任何抓取限制。

**對自動化請求的過濾（如實說明）**

開發時發現，User-Agent 含 `python-requests` 的請求會被官網回應 404，表示網站會過濾部分自動化流量。
作者知情後決定繼續，做法如下：

- 使用自訂 User-Agent `cpbl-stats-portfolio/0.1 (personal learning project)`，明確標示為個人學習專案，
  沒有偽裝成一般瀏覽器。
- 首次連線時 CDN 會設定 cookie 並重新導向，由 `requests.Session` 正常接受，與一般瀏覽器行為相同。
- 每個請求間隔 2~3 秒（單季約 25 個請求；1990–2026 全部約 480 個）。
- 抓取歷史資料時曾遇到一次伺服器斷線。之後改為：斷線或伺服器忙碌（429/503）時等待 60、120 秒各重試一次，
  仍失敗就停止，不持續重試。
- 不使用代理或 IP 輪替，不破解任何驗證機制。
- 只取公開的比賽統計數據，不抓取個人資料。

**線上展示頁**：GitHub Pages 的網址是公開的，`site-data/` 內含 1990–2026 的球員成績，
任何知道網址的人都看得到。這是作者個人使用的非營利展示頁；原始 HTML、原始 CSV 與資料庫仍不放進 repo。
若中華職棒大聯盟提出要求，會立即移除 `site-data/` 並關閉線上展示。

若官網日後明確禁止此類存取（例如發布 robots.txt 規則或使用條款），應停止使用本腳本。

**僅供個人學習研究使用**，請勿用於商業用途或大量重新散布數據。

## 授權

- **程式碼**：[MIT License](LICENSE)。
- **數據**：`site-data/` 以及 `scraper.py` 取得的所有棒球數據，版權屬中華職棒大聯盟，**不在 MIT 授權範圍內**。
