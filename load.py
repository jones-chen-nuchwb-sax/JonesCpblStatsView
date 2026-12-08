"""把 scraper.py 產生的 CSV 寫進 SQLite（cpbl.db）。

可重複執行：以 (player_id, season) 為 key 做 upsert，重跑不會產生重複資料。
資料表結構變更後請先刪除 cpbl.db 再執行（SQLite 的 create_all 不會修改既有資料表）。

用法：
  python load.py               # 載入 data/raw 下所有球季
  python load.py --year 2026   # 只載入單一球季
"""

from __future__ import annotations

import argparse
import csv
from collections import defaultdict
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert

from db import BattingSeason, PitchingSeason, Player, SessionLocal, TeamSeason, init_db

RAW_DIR = Path(__file__).parent / "data" / "raw"
NO_POSITION = "-"  # 官網未提供守備位置（只有現役一軍名單有），照實留空，不猜測
MISSING_NAME = "（官網未提供姓名）"

BATTING_STATS = ["G", "PA", "AB", "H", "2B", "3B", "HR", "BB", "HBP", "SO", "SF", "SB"]
PITCHING_STATS = ["G", "GS", "IP_outs", "H", "ER", "HR", "BB", "HBP", "SO", "BF", "W", "L", "SV"]


def ip_to_outs(ip: str) -> int:
    """官網投球局數 '50.2' 代表 50 又 2/3 局 → 152 個出局數。"""
    whole, _, frac = ip.partition(".")
    if frac not in ("", "0", "1", "2"):
        raise ValueError(f"無法解析的投球局數：{ip!r}")
    return int(whole) * 3 + int(frac or 0)


def read_csv(name: str) -> list[dict]:
    with (RAW_DIR / name).open(encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh))


def aggregate(rows: list[dict], stats: list[str], volume: str) -> dict[str, dict]:
    """同一球員同一季若出現在多隊（季中轉隊），累積數相加，球隊取 volume（打席/面對打者）較多的一隊。"""
    merged: dict[str, dict] = {}
    for r in rows:
        pid = r["player_id"]
        if pid not in merged:
            merged[pid] = {"name": r["name"], "season": int(r["season"]), "teams": defaultdict(int),
                           **{s: 0 for s in stats}}
        m = merged[pid]
        for s in stats:
            m[s] += int(r[s])
        m["teams"][r["team"]] += int(r[volume])
    for m in merged.values():
        m["team"] = max(m.pop("teams").items(), key=lambda kv: kv[1])[0]
    return merged


def upsert(session, model, rows: list[dict], keys: list[str]) -> None:
    # SQLite 單一語句的參數數量有上限，分批寫入
    for i in range(0, len(rows), 500):
        stmt = insert(model).values(rows[i:i + 500])
        stmt = stmt.on_conflict_do_update(
            index_elements=keys,
            set_={c.name: stmt.excluded[c.name] for c in model.__table__.columns if c.name not in keys},
        )
        session.execute(stmt)


def stat_rows(merged: dict, stats: list[str]) -> list[dict]:
    return [{"player_id": pid, "season": m["season"], "team": m["team"], **{s: m[s] for s in stats}}
            for pid, m in merged.items()]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", type=int, help="只載入單一球季；省略則載入所有已抓取的球季")
    args = ap.parse_args()
    years = [args.year] if args.year else sorted(int(p.stem.split("_")[1]) for p in RAW_DIR.glob("batting_*.csv"))

    roster_path = RAW_DIR / "roster_current.csv"
    roster = {r["player_id"]: r for r in read_csv(roster_path.name)} if roster_path.exists() else {}

    init_db()
    with SessionLocal.begin() as session:
        batting_all, pitching_all = [], []
        team_games: dict[tuple[int, str], int] = defaultdict(int)
        for year in years:
            pitching_rows = read_csv(f"pitching_{year}.csv")
            for r in pitching_rows:
                r["IP_outs"] = ip_to_outs(r["IP"])
                # 在合併轉隊球員之前計算各隊出賽數（先發數加總），合併後就分不出來了
                team_games[(year, r["team"])] += int(r["GS"])
            batting_all += stat_rows(aggregate(read_csv(f"batting_{year}.csv"), BATTING_STATS, "PA"), BATTING_STATS)
            pitching_all += stat_rows(aggregate(pitching_rows, PITCHING_STATS, "BF"), PITCHING_STATS)

        upsert(session, TeamSeason, [{"season": y, "team": t, "G": g} for (y, t), g in team_games.items()],
               ["season", "team"])
        upsert(session, BattingSeason, batting_all, ["player_id", "season"])
        upsert(session, PitchingSeason, pitching_all, ["player_id", "season"])

        # players：球隊取資料庫中該球員「最近一季」的球隊（含先前載入的球季，只載入舊球季時不會蓋掉）；
        # 守備位置以官網現役名單為準，名單外（退休、二軍等）的球員：有投球成績者標「投手」，其餘標「-」。
        latest: dict[str, tuple[int, str]] = {}
        pitchers = set(session.scalars(select(PitchingSeason.player_id).distinct()))
        for model in (BattingSeason, PitchingSeason):
            for pid, season, team in session.execute(select(model.player_id, model.season, model.team)):
                if pid not in latest or season > latest[pid][0]:
                    latest[pid] = (season, team)
        names = {r["player_id"]: r["name"] for year in years for kind in ("batting", "pitching")
                 for r in read_csv(f"{kind}_{year}.csv")}
        known = dict(session.execute(select(Player.player_id, Player.name)).all())
        players = []
        for pid, (_, team) in latest.items():
            if pid in roster:
                position, team = roster[pid]["position"], roster[pid]["team"]
            else:
                position = "投手" if pid in pitchers else NO_POSITION
            # 官網極少數紀錄的球員連結沒有姓名（例：2022 中信兄弟 acnt=0000006837），照實標示，不猜測；
            # 數據仍保留，否則聯盟加總（FIP 常數、規定門檻）會失真
            name = names.get(pid) or known.get(pid) or MISSING_NAME
            players.append({"player_id": pid, "name": name, "team": team, "position": position})
        upsert(session, Player, players, ["player_id"])

    print(f"{years[0]}~{years[-1]}（{len(years)} 季）：team_season {len(team_games)}、players {len(players)}、"
          f"batting_season {len(batting_all)}、pitching_season {len(pitching_all)} 筆已 upsert")


if __name__ == "__main__":
    main()
