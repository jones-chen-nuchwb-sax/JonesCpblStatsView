"""驗證：本專案算出的「規定打者／規定投手」與官網公布名單是否一致（逐季、逐人比對）。

規定門檻 = 球員所屬球隊的出賽數 × 3.1（打席）/ × 1.0（局），球隊出賽數取自 team_season。
官網名單來自 scraper.py 存下的 data/raw/qualified_<year>.csv。

用法：python validate.py
"""

from __future__ import annotations

import csv
from collections import defaultdict
from pathlib import Path

from sqlalchemy import select

import metrics
from db import BattingSeason, PitchingSeason, SessionLocal, TeamSeason

RAW_DIR = Path(__file__).parent / "data" / "raw"


def main() -> None:
    mismatched = 0
    with SessionLocal() as s:
        seasons = sorted(set(s.scalars(select(PitchingSeason.season))))
        print("球季  隊數  平均場數  規定打者(本專案/官網)  規定投手(本專案/官網)")
        for season in seasons:
            pitching = s.scalars(select(PitchingSeason).where(PitchingSeason.season == season)).all()
            batting = s.scalars(select(BattingSeason).where(BattingSeason.season == season)).all()
            team_games = dict(s.execute(select(TeamSeason.team, TeamSeason.G).where(TeamSeason.season == season)).all())
            n_teams = len(team_games)
            games = metrics.team_games(sum(team_games.values()), n_teams)
            ours = {
                "batting": {b.player_id for b in batting if b.PA >= metrics.qualified_pa(team_games[b.team])},
                "pitching": {p.player_id for p in pitching
                             if metrics.outs_to_ip(p.IP_outs) >= metrics.qualified_ip(team_games[p.team])},
            }
            official = defaultdict(set)
            path = RAW_DIR / f"qualified_{season}.csv"
            if path.exists():
                with path.open(encoding="utf-8-sig") as fh:
                    for r in csv.DictReader(fh):
                        official[r["group"]].add(r["player_id"])
            flags = []
            for group in ("batting", "pitching"):
                if ours[group] != official[group]:
                    mismatched += 1
                    flags.append(f"{group}: 僅本專案 {sorted(ours[group] - official[group])}，"
                                 f"僅官網 {sorted(official[group] - ours[group])}")
            print(f"{season}  {n_teams:>4}  {games:>8.1f}  {len(ours['batting']):>10} / {len(official['batting']):<10}"
                  f"{len(ours['pitching']):>10} / {len(official['pitching']):<6} {'OK' if not flags else '不一致'}")
            for f in flags:
                print("      " + f)
    print(f"\n{len(seasons)} 季中，不一致的名單：{mismatched} 份")


if __name__ == "__main__":
    main()
