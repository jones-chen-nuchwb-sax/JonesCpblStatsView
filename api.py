"""FastAPI 服務：提供球季列表、球員查詢、單一球員（原始＋進階數據）、排行榜與相似球員。

啟動：uvicorn api:app --reload
文件：http://127.0.0.1:8000/docs
前端：http://127.0.0.1:8000/
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from sqlalchemy import func, select

import metrics
import similar
from db import BattingSeason, PitchingSeason, Player, SessionLocal, TeamSeason

app = FastAPI(title="CPBL 進階數據 API", description="中華職棒一軍例行賽原始數據與即時計算的進階數據（僅供個人學習研究使用）")

BATTING_RAW = ["G", "PA", "AB", "H", "2B", "3B", "HR", "BB", "HBP", "SO", "SF", "SB"]
PITCHING_RAW = ["G", "GS", "IP_outs", "H", "ER", "HR", "BB", "HBP", "SO", "BF", "W", "L", "SV"]
BATTING_STATS = ["AVG", "OBP", "SLG", "OPS", "OPS+", "ISO", "BB%", "K%", "BABIP"]
PITCHING_STATS = ["ERA", "ERA+", "WHIP", "K/9", "BB/9", "K/BB", "BABIP", "FIP"]
# 越小越好的指標，排行榜由小到大排序
ASCENDING = {("batting", "K%"), ("pitching", "ERA"), ("pitching", "WHIP"),
             ("pitching", "BB/9"), ("pitching", "BABIP"), ("pitching", "FIP")}


def batting_raw(row: BattingSeason) -> dict:
    return {"season": row.season, "team": row.team,
            **{k: getattr(row, {"2B": "B2", "3B": "B3"}.get(k, k)) for k in BATTING_RAW}}


def pitching_raw(row: PitchingSeason) -> dict:
    d = {"season": row.season, "team": row.team, **{k: getattr(row, k) for k in PITCHING_RAW}}
    d["IP"] = metrics.ip_display(row.IP_outs)
    return d


class SeasonContext:
    """單一球季的聯盟層級數值：各隊出賽數（→ 規定門檻）、聯盟 OBP/SLG（→ OPS+）、FIP 常數。

    全部從當季資料即時計算，不寫死任何常數。
    """

    def __init__(self, session, season: int) -> None:
        pitching = session.scalars(select(PitchingSeason).where(PitchingSeason.season == season)).all()
        batting = session.scalars(select(BattingSeason).where(BattingSeason.season == season)).all()
        if not pitching or not batting:
            raise HTTPException(404, f"資料庫沒有 {season} 球季的資料")
        self.season = season
        # 規定門檻依「球員所屬球隊」的出賽數計算，與官網一致
        # （例：1999 年各隊出賽 91~94 場不等，用聯盟平均會漏掉官網認定的規定投手）
        self.team_games: dict[str, int] = dict(
            session.execute(select(TeamSeason.team, TeamSeason.G).where(TeamSeason.season == season)).all())
        self.n_teams = len(self.team_games)
        self.games = metrics.team_games(sum(self.team_games.values()), self.n_teams)  # 聯盟平均，顯示用
        self.league_batting = metrics.league_batting_totals([batting_raw(b) for b in batting])
        league_pitching = metrics.league_pitching_totals([pitching_raw(p) for p in pitching])
        self.c_fip = metrics.fip_constant(league_pitching)
        self.lg_era = metrics.era(league_pitching["ER"], league_pitching["IP"])

    def batting(self, row: BattingSeason) -> dict:
        raw = batting_raw(row)
        return {"season": row.season, "team": row.team, "raw": raw,
                "advanced": metrics.batting_metrics(raw, self.league_batting),
                "qualified": row.PA >= metrics.qualified_pa(self.team_games.get(row.team, self.games))}

    def pitching(self, row: PitchingSeason) -> dict:
        raw = pitching_raw(row)
        return {"season": row.season, "team": row.team, "raw": raw,
                "advanced": metrics.pitching_metrics(raw, self.c_fip, self.lg_era),
                "qualified": metrics.outs_to_ip(row.IP_outs) >= metrics.qualified_ip(self.team_games.get(row.team, self.games))}


def latest_season(session) -> int:
    season = session.scalar(select(func.max(BattingSeason.season)))
    if season is None:
        raise HTTPException(503, "資料庫沒有資料，請先執行 scraper.py 與 load.py")
    return season


def player_dict(p: Player) -> dict:
    return {"player_id": p.player_id, "name": p.name, "team": p.team, "position": p.position}


@app.get("/seasons", summary="資料庫中的球季、球隊數與每隊出賽數")
def list_seasons():
    with SessionLocal() as s:
        rows = s.execute(select(TeamSeason.season, func.count(), func.sum(TeamSeason.G))
                         .group_by(TeamSeason.season).order_by(TeamSeason.season.desc())).all()
    return [{"season": season, "teams": n, "games": round(metrics.team_games(g, n), 1)} for season, n, g in rows]


@app.get("/players", summary="球員列表，可依球季、球隊、守備位置篩選")
def list_players(
    team: str | None = None,
    position: str | None = None,
    season: int | None = Query(None, description="指定時只列出該季有出賽的球員，球隊以該季所屬球隊為準"),
):
    with SessionLocal() as s:
        if season is None:
            q = select(Player)
            if team:
                q = q.where(Player.team == team)
            if position:
                q = q.where(Player.position == position)
            return [player_dict(p) for p in s.scalars(q.order_by(Player.team, Player.position, Player.player_id))]

        result: dict[str, dict] = {}
        for model in (BattingSeason, PitchingSeason):
            q = select(Player, model.team).join(model).where(model.season == season)
            if team:
                q = q.where(model.team == team)
            if position:
                q = q.where(Player.position == position)
            for p, season_team in s.execute(q):
                result.setdefault(p.player_id, {**player_dict(p), "team": season_team})
        return sorted(result.values(), key=lambda p: (p["team"], p["position"], p["player_id"]))


@app.get("/players/{player_id}", summary="單一球員各球季原始數據＋即時計算的進階數據")
def get_player(player_id: str, season: int | None = Query(None, description="省略時回傳所有球季")):
    with SessionLocal() as s:
        p = s.get(Player, player_id)
        if p is None:
            raise HTTPException(404, f"找不到球員 {player_id}")
        contexts: dict[int, SeasonContext] = {}

        def ctx(year: int) -> SeasonContext:
            if year not in contexts:
                contexts[year] = SeasonContext(s, year)
            return contexts[year]

        result = {**player_dict(p), "batting": [], "pitching": []}
        for model, key in ((BattingSeason, "batting"), (PitchingSeason, "pitching")):
            q = select(model).where(model.player_id == player_id).order_by(model.season)
            if season:
                q = q.where(model.season == season)
            for row in s.scalars(q):
                c = ctx(row.season)
                result[key].append(c.batting(row) if key == "batting" else c.pitching(row))
        return result


@app.get("/leaderboard", summary="進階數據排行榜")
def leaderboard(
    stat: str = Query("OPS", description=f"打者：{', '.join(BATTING_STATS)}；投手：{', '.join(PITCHING_STATS)}"),
    group: Literal["batting", "pitching"] | None = Query(
        None, description="打者或投手；省略時依 stat 判斷（BABIP 兩邊都有，省略時視為打者）"),
    limit: int = Query(10, ge=1, le=200),
    qualified: bool = Query(True, description="只列出達規定打席／規定投球局數的球員（依該季每隊出賽數計算）"),
    season: int | None = Query(None, description="省略時為最近一季"),
):
    if group is None:
        if stat not in BATTING_STATS + PITCHING_STATS:
            raise HTTPException(422, f"不支援 stat={stat}，打者：{BATTING_STATS}；投手：{PITCHING_STATS}")
        group = "batting" if stat in BATTING_STATS else "pitching"
    valid = BATTING_STATS if group == "batting" else PITCHING_STATS
    if stat not in valid:
        raise HTTPException(422, f"{group} 不支援 stat={stat}，可用：{valid}")

    with SessionLocal() as s:
        season = season or latest_season(s)
        c = SeasonContext(s, season)
        model = BattingSeason if group == "batting" else PitchingSeason
        rows = []
        for row, p in s.execute(select(model, Player).join(Player).where(model.season == season)):
            entry = c.batting(row) if group == "batting" else c.pitching(row)
            if qualified and not entry["qualified"]:
                continue
            volume = {"PA": row.PA} if group == "batting" else {"IP": entry["raw"]["IP"]}
            rows.append({**player_dict(p), "team": row.team, **volume, "value": entry["advanced"][stat]})

    rows = [r for r in rows if r["value"] is not None]
    rows.sort(key=lambda r: r["value"], reverse=(group, stat) not in ASCENDING)
    rows = rows[:limit]
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    # 各隊出賽數可能不同，門檻以「各隊出賽數」計算；回傳聯盟平均值供顯示
    threshold = metrics.qualified_pa(c.games) if group == "batting" else metrics.qualified_ip(c.games)
    return {"season": season, "stat": stat, "group": group, "qualified": qualified,
            "team_games": round(c.games, 1), "team_games_by_team": c.team_games,
            "qualified_threshold": round(threshold, 1), "results": rows}


@app.get("/players/{player_id}/similar", summary="同球季成績最相似的球員（z-score 標準化 + 歐氏距離）")
def similar_players(
    player_id: str,
    group: Literal["batting", "pitching"] | None = Query(None, description="省略時：有投球成績者視為投手"),
    limit: int = Query(5, ge=1, le=50),
    season: int | None = Query(None, description="省略時為該球員最近一季"),
):
    with SessionLocal() as s:
        if s.get(Player, player_id) is None:
            raise HTTPException(404, f"找不到球員 {player_id}")
        if season is None:
            season = s.scalar(select(func.max(BattingSeason.season)).where(BattingSeason.player_id == player_id))
            pitch_season = s.scalar(select(func.max(PitchingSeason.season)).where(PitchingSeason.player_id == player_id))
            season = max(x for x in (season, pitch_season) if x is not None)
        if group is None:
            group = "pitching" if s.get(PitchingSeason, (player_id, season)) else "batting"
        c = SeasonContext(s, season)

        candidates: dict[str, dict] = {}
        info: dict[str, dict] = {}
        model = BattingSeason if group == "batting" else PitchingSeason
        features = similar.BATTING_FEATURES if group == "batting" else similar.PITCHING_FEATURES
        for row, p in s.execute(select(model, Player).join(Player).where(model.season == season)):
            if group == "batting":
                enough, entry = row.PA >= similar.MIN_PA, c.batting(row)
                volume = {"PA": row.PA}
            else:
                enough, entry = metrics.outs_to_ip(row.IP_outs) >= similar.MIN_IP, c.pitching(row)
                volume = {"IP": entry["raw"]["IP"]}
            if enough or row.player_id == player_id:
                candidates[p.player_id] = entry["advanced"]
                info[p.player_id] = {**player_dict(p), "team": row.team, **volume}

    if player_id not in candidates:
        raise HTTPException(404, f"球員 {player_id} 在 {season} 球季沒有{'打擊' if group == 'batting' else '投球'}成績")
    result = similar.nearest(player_id, candidates, features, limit)
    if not result:
        raise HTTPException(422, "此球員有指標無法計算（分母為 0），無法比較相似度")
    target = candidates[player_id]
    return {
        "player": {**info[player_id], **{f: target[f] for f in features}},
        "group": group, "season": season, "features": features,
        "pool": f"{len(candidates)} 位球員（{'PA ≥ ' + str(similar.MIN_PA) if group == 'batting' else 'IP ≥ ' + str(similar.MIN_IP)}）",
        "results": [{**info[pid], "distance": d, **{f: candidates[pid][f] for f in features}} for pid, d in result],
    }


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(Path(__file__).parent / "index.html")
