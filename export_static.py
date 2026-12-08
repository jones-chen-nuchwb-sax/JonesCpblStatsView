"""把資料庫匯出成靜態 JSON（site-data/），讓 index.html 在 GitHub Pages 上不需後端也能運作。

GitHub Pages 只能提供靜態檔案，無法執行 FastAPI。這支腳本把 API 會回傳的內容事先算好存成 JSON：
  site-data/seasons.json                  = GET /seasons
  site-data/players/all.json              = GET /players
  site-data/players/<season>.json         = GET /players?season=<season>
  site-data/player/<player_id>.json       = GET /players/<player_id>
  site-data/leaderboard/<season>.json     該季所有球員的進階數據；排序、篩選由前端完成

進階數據直接使用 api.py 的 SeasonContext 計算，與 API 回傳值出自同一套邏輯。
本機以 FastAPI 執行時前端仍走 API；只有偵測不到 API 時才讀這些檔案。

用法：python export_static.py   （資料更新後重新執行，再 commit site-data/）
"""

from __future__ import annotations

import json
import shutil
from collections import defaultdict
from pathlib import Path

from sqlalchemy import select

import api
from db import BattingSeason, PitchingSeason, Player, SessionLocal

OUT = Path(__file__).parent / "site-data"


def compact(obj):
    """浮點數保留 6 位小數，縮小檔案；不影響前端顯示（最多顯示到小數第 3 位）。"""
    if isinstance(obj, float):
        return round(obj, 6)
    if isinstance(obj, dict):
        return {k: compact(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [compact(v) for v in obj]
    return obj


def write(path: str, data) -> None:
    p = OUT / path
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(compact(data), ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def main() -> None:
    if OUT.exists():
        shutil.rmtree(OUT)  # 整個重建，避免留下已不存在球員的舊檔

    seasons = api.list_seasons()
    write("seasons.json", seasons)
    write("players/all.json", api.list_players(team=None, position=None, season=None))

    careers: dict[str, dict] = {}
    with SessionLocal() as s:
        players = {p.player_id: p for p in s.scalars(select(Player))}
        for pid, p in players.items():
            careers[pid] = {**api.player_dict(p), "batting": [], "pitching": []}

        for season in sorted(x["season"] for x in seasons):
            write(f"players/{season}.json", api.list_players(team=None, position=None, season=season))
            c = api.SeasonContext(s, season)
            board = {"season": season, "team_games": round(c.games, 1), "team_games_by_team": c.team_games,
                     "threshold": {"batting": round(api.metrics.qualified_pa(c.games), 1),
                                   "pitching": round(api.metrics.qualified_ip(c.games), 1)},
                     "batting": [], "pitching": []}
            for model, group in ((BattingSeason, "batting"), (PitchingSeason, "pitching")):
                for row in s.scalars(select(model).where(model.season == season).order_by(model.player_id)):
                    entry = c.batting(row) if group == "batting" else c.pitching(row)
                    careers[row.player_id][group].append(entry)
                    volume = {"PA": row.PA} if group == "batting" else {"IP": entry["raw"]["IP"]}
                    board[group].append({**api.player_dict(players[row.player_id]), "team": row.team, **volume,
                                         "qualified": entry["qualified"], "stats": entry["advanced"]})
            write(f"leaderboard/{season}.json", board)

    for pid, career in careers.items():
        write(f"player/{pid}.json", career)

    files = list(OUT.rglob("*.json"))
    size = sum(f.stat().st_size for f in files) / 1024 / 1024
    print(f"已匯出 {len(files)} 個 JSON（{size:.1f} MB）→ {OUT}")


if __name__ == "__main__":
    main()
