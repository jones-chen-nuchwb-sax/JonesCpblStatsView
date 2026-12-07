"""從中華職棒官網抓取一軍例行賽「全隊全員」的打擊與投球成績，存成 CSV 備份。

資料來源（皆為公開頁面）：
  - 全記錄查詢 https://www.cpbl.com.tw/stats/recordall            → 每季有哪些球隊（代碼、當年隊名）、官網規定球員名單
  - 團隊成績   https://www.cpbl.com.tw/team/teamscore?ClubNo=XXX  → 全隊每位出賽球員的累積數據
  - 球員列表   https://www.cpbl.com.tw/team?ClubNo=XXX            → 現役球員守備位置

合規：
  - 官網沒有 robots.txt（請求回傳「找不到網頁」），無抓取限制規則
  - 每個請求間隔 2~3 秒，User-Agent 明確標示為個人學習專案
  - 斷線或伺服器忙碌時等待 60、120 秒各重試一次，仍失敗即停止
  - 只做一般瀏覽器會做的事：接受 CDN cookie、送出頁面上的查詢表單（含頁面提供的 token）
  - 不使用代理、不偽裝瀏覽器、不破解任何驗證
  - 已抓過的球季預設跳過，不重複發請求

用法：
  python scraper.py                       # 只抓 2026
  python scraper.py --start 1990 --end 2026
  python scraper.py --year 2015 --force   # 重新抓取已存在的球季
輸出（data/raw/）：
  batting_<year>.csv / pitching_<year>.csv   打者 / 投手原始數據（一人一隊一列）
  qualified_<year>.csv                       官網列出的規定打者與規定投手（驗證門檻用）
  roster_current.csv                         現役球員守備位置
  html/*.html                                原始 HTML（除錯用，不進 git）
"""

from __future__ import annotations

import argparse
import csv
import random
import re
import time
from pathlib import Path

import requests
from bs4 import BeautifulSoup

BASE = "https://www.cpbl.com.tw"
# 注意：官網會擋 UA 含 "python-requests" 的請求（回 404）。本專案使用以下自訂 UA，
# 明確標示為個人學習專案；這是作者知情後的決定，見 README「資料來源與合規說明」。
USER_AGENT = "cpbl-stats-portfolio/0.1 (personal learning project)"
RAW_DIR = Path(__file__).parent / "data" / "raw"
HTML_DIR = RAW_DIR / "html"

KIND_REGULAR_SEASON = "A"  # 一軍例行賽
POSITION_BATTING = "01"
POSITION_PITCHING = "02"

# 名單頁上的「守備位置」只保留球員，排除教練職稱
PLAYER_POSITIONS = {"投手", "捕手", "一壘手", "二壘手", "三壘手", "游擊手",
                    "左外野手", "中外野手", "右外野手", "內野手", "外野手", "指定打擊"}

# 官網表頭 → CSV 欄位。以表頭文字對應而非欄位順序，官網調整欄位順序時不會默默抓錯。
BATTING_COLUMNS = {
    "出賽數": "G", "打席": "PA", "打數": "AB", "安打": "H", "二安": "2B", "三安": "3B",
    "全壘打": "HR", "四壞球": "BB", "死球": "HBP", "被三振": "SO", "犧飛": "SF", "盜壘": "SB",
}
PITCHING_COLUMNS = {
    "出賽數": "G", "先發": "GS", "投球局數": "IP", "被安打": "H", "自責分": "ER", "被全壘打": "HR",
    "四壞": "BB", "死球": "HBP", "奪三振": "SO", "打席": "BF",
    "勝場": "W", "敗場": "L", "救援成功": "SV",
}


class Fetcher:
    """集中管理 session、延遲與 User-Agent，確保每個請求都遵守同一套規則。"""

    def __init__(self) -> None:
        self.session = requests.Session()
        self.session.headers["User-Agent"] = USER_AGENT
        self._last = 0.0
        self.count = 0

    # 請求間隔（秒）。抓多個球季時請求數較多，取 2~3 秒以降低對官網的負擔
    MIN_GAP, MAX_GAP = 2.0, 3.0
    # 斷線或伺服器忙碌（429/503）時的等待時間；全部用完仍失敗就停止，不持續重試
    BACKOFF = (60, 120)

    def _wait(self) -> None:
        gap = random.uniform(self.MIN_GAP, self.MAX_GAP)
        elapsed = time.monotonic() - self._last
        if elapsed < gap:
            time.sleep(gap - elapsed)
        self._last = time.monotonic()
        self.count += 1

    def _request(self, method: str, path: str, **kw) -> str:
        for attempt in range(len(self.BACKOFF) + 1):
            self._wait()
            try:
                r = self.session.request(method, BASE + path, timeout=30, **kw)
                if r.status_code not in (429, 503):
                    r.raise_for_status()
                    return r.text
                problem = f"HTTP {r.status_code}"
            except requests.ConnectionError as e:
                problem = f"連線中斷（{type(e).__name__}）"
            if attempt == len(self.BACKOFF):
                raise RuntimeError(f"{path} 重試後仍失敗：{problem}。停止抓取，已完成的球季不受影響，稍後可直接重跑續抓")
            print(f"  ! {problem}，等待 {self.BACKOFF[attempt]} 秒後重試")
            time.sleep(self.BACKOFF[attempt])

    def get(self, path: str) -> str:
        return self._request("GET", path)

    def post(self, path: str, data: dict) -> str:
        return self._request("POST", path, data=data)


def save_html(name: str, html: str) -> None:
    HTML_DIR.mkdir(parents=True, exist_ok=True)
    (HTML_DIR / name).write_text(html, encoding="utf-8")


def to_number(text: str) -> str:
    """'（3）' 之類的括號值去掉括號；其餘原樣保留，型別轉換交給載入階段。"""
    return text.strip().strip("（）()")


def query_form(html: str) -> tuple[str, dict]:
    """取出頁面上的查詢表單 action 與隱藏欄位（含官網提供的表單 token）。"""
    form = BeautifulSoup(html, "html.parser").find("form", id="MainForm")
    if form is None:
        raise RuntimeError("頁面上找不到查詢表單，官網結構可能已變更")
    return form["action"], {i["name"]: i.get("value", "") for i in form.find_all("input") if i.get("name")}


def returned_year(html: str) -> int | None:
    """官網查不到指定年份時不會報錯，而是回傳預設年份的資料；頁面裡的 year 才是實際年份。"""
    m = re.search(r"year:\s*'(\d{4})'", html)
    return int(m.group(1)) if m else None


def person_id(href: str) -> str:
    return re.search(r"acnt=(\d+)", href, re.I).group(1)


# ---------------- 每季球隊與官網規定名單 ----------------

def fetch_season_index(f: Fetcher, form: tuple[str, dict], year: int) -> tuple[dict[str, str], list[dict]]:
    """從「全記錄查詢」的規定打者與規定投手名單，取得當季球隊（代碼 → 當年隊名）與規定球員。"""
    action, base = form
    clubs: dict[str, str] = {}
    qualified = []
    for group, position in (("batting", POSITION_BATTING), ("pitching", POSITION_PITCHING)):
        page = 1
        while True:
            data = dict(base, ExecAction="Q", IndexOfPages=str(page), PageSize="60",
                        KindCode=KIND_REGULAR_SEASON, Year=str(year), Online="01",
                        Position=position, DefenceType="99")
            html = f.post(action, data)
            if returned_year(html) != year:
                raise RuntimeError(f"全記錄查詢回傳 {returned_year(html)} 年，不是要求的 {year} 年")
            save_html(f"recordall_{year}_{position}_p{page}.html", html)
            soup = BeautifulSoup(html, "html.parser")
            for a in soup.select('span.team_logo a[href*="TeamNo="]'):
                clubs[re.search(r"TeamNo=(\w{3})", a["href"]).group(1)] = a.get("title") or a.get_text(strip=True)
            for a in soup.select('table span.name a[href*="person?"]'):
                qualified.append({"season": year, "group": group, "player_id": person_id(a["href"]),
                                  "name": a.get_text(strip=True)})
            pages = [int(x.get_text()) for x in soup.select(".pages a") if x.get_text().isdigit()]
            if page >= max(pages, default=1):
                break
            page += 1
    return clubs, qualified


# ---------------- 團隊成績 ----------------

def parse_stats_table(html: str, columns: dict[str, str]) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    table = soup.find("table")
    if table is None:
        return []
    rows = table.find_all("tr")
    header = [c.get_text(strip=True) for c in rows[0].find_all(["th", "td"])]
    missing = [h for h in columns if h not in header]
    if missing:
        raise RuntimeError(f"表頭缺少欄位 {missing}，實際表頭：{header}")
    idx = {columns[h]: header.index(h) for h in columns}
    out = []
    for tr in rows[1:]:
        cells = tr.find_all("td")
        if len(cells) != len(header):
            continue
        link = cells[0].find("a", href=re.compile("person", re.I))
        if link is None:
            continue
        rec = {"player_id": person_id(link["href"]), "name": link.get_text(strip=True)}
        for key, i in idx.items():
            rec[key] = to_number(cells[i].get_text(strip=True))
        out.append(rec)
    return out


def fetch_team_season(f: Fetcher, form: tuple[str, dict], club: str, year: int) -> tuple[list[dict], list[dict]] | None:
    """以球隊頁的查詢表單分別 POST 打擊與投球成績。回傳年份與要求不符時回傳 None。"""
    action, base = form
    result = []
    for position, columns in ((POSITION_BATTING, BATTING_COLUMNS), (POSITION_PITCHING, PITCHING_COLUMNS)):
        html = f.post(action, dict(base, KindCode=KIND_REGULAR_SEASON, Year=str(year),
                                   Position=position, DefendStation=""))
        got = returned_year(html)
        if got != year:
            print(f"  ! {club} 要求 {year} 年，官網回傳 {got} 年，跳過")
            return None
        save_html(f"teamscore_{club}_{year}_{position}.html", html)
        result.append(parse_stats_table(html, columns))
    return result[0], result[1]


# ---------------- 現役名單（守備位置） ----------------

def parse_roster(html: str) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    team_name = soup.select_one("div.team_name").get_text(strip=True)
    players = []
    for pos_div in soup.select("div.pos"):
        pos = pos_div.get_text(strip=True)
        if pos not in PLAYER_POSITIONS:
            continue
        link = pos_div.find_parent("div").select_one('a[href*="person?"]')
        players.append({"player_id": person_id(link["href"]), "name": link.get_text(strip=True),
                        "team": team_name, "position": pos})
    return players


# ---------------- 主流程 ----------------

def write_csv(path: Path, rows: list[dict], fields: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def season_files(year: int) -> list[Path]:
    return [RAW_DIR / f"{kind}_{year}.csv" for kind in ("batting", "pitching", "qualified")]


def scrape_season(f: Fetcher, index_form, team_forms: dict, year: int) -> list[str]:
    clubs, qualified = fetch_season_index(f, index_form, year)
    batting, pitching = [], []
    for club, team_name in sorted(clubs.items()):
        if club not in team_forms:
            team_forms[club] = query_form(f.get(f"/team/teamscore?ClubNo={club}"))
        got = fetch_team_season(f, team_forms[club], club, year)
        if got is None:
            continue
        bat, pit = got
        for r in bat + pit:
            r.update(season=year, team=team_name, club=club)
        batting += bat
        pitching += pit
        print(f"  {club} {team_name}: 打者 {len(bat)}、投手 {len(pit)}")

    common = ["player_id", "name", "team", "club", "season"]
    # 先寫到暫存檔再改名：中途中斷時不會留下「看起來完整」的半份資料
    for name, rows, fields in (
        (f"batting_{year}.csv", batting, common + list(BATTING_COLUMNS.values())),
        (f"pitching_{year}.csv", pitching, common + list(PITCHING_COLUMNS.values())),
        (f"qualified_{year}.csv", qualified, ["season", "group", "player_id", "name"]),
    ):
        tmp = RAW_DIR / (name + ".tmp")
        write_csv(tmp, rows, fields)
        tmp.replace(RAW_DIR / name)
    print(f"{year}：{len(clubs)} 隊、打者 {len(batting)} 列、投手 {len(pitching)} 列、官網規定球員 {len(qualified)} 人")
    return sorted(clubs)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--year", type=int, help="只抓單一球季")
    ap.add_argument("--start", type=int, default=2026)
    ap.add_argument("--end", type=int, default=2026)
    ap.add_argument("--force", action="store_true", help="重新抓取已存在的球季")
    ap.add_argument("--no-roster", action="store_true", help="不抓現役名單")
    args = ap.parse_args()
    years = [args.year] if args.year else list(range(args.start, args.end + 1))

    f = Fetcher()
    index_form = None
    team_forms: dict[str, tuple[str, dict]] = {}
    for year in years:
        if not args.force and all(p.exists() for p in season_files(year)):
            print(f"{year}：已存在，跳過（--force 可重抓）")
            continue
        if index_form is None:
            index_form = query_form(f.get("/stats/recordall"))
        scrape_season(f, index_form, team_forms, year)

    if not args.no_roster:
        # 現役名單只有官網目前的一軍登錄名單；球隊代碼取自最近一季的資料
        latest = max(int(p.stem.split("_")[1]) for p in RAW_DIR.glob("batting_*.csv"))
        with (RAW_DIR / f"batting_{latest}.csv").open(encoding="utf-8-sig") as fh:
            clubs = sorted({r["club"] for r in csv.DictReader(fh)})
        roster = []
        for club in clubs:
            roster += parse_roster(f.get(f"/team?ClubNo={club}"))
        write_csv(RAW_DIR / "roster_current.csv", roster, ["player_id", "name", "team", "position"])
        print(f"現役名單：{len(roster)} 人（{latest} 年 {len(clubs)} 隊）")

    print(f"本次共發出 {f.count} 個請求")


if __name__ == "__main__":
    main()
