"""進階數據計算模組：純函式，不碰資料庫。

所有函式輸入原始累積數、輸出計算結果；分母為 0 時回傳 None（例如 0 打數的 AVG），
不回傳 0，避免「沒有資料」被誤認為「表現為 0」。
"""

from __future__ import annotations

from typing import Mapping

# ---- 規定打席 / 規定投球局數（排行榜過濾用）----
# 中職規定：規定打席 = 球隊出賽數 × 3.1；規定投球局數 = 球隊出賽數 × 1.0
# 各年賽程場數不同（90、100、120 場…），球隊出賽數由 team_games() 從當季先發數推算，不寫死。
QUALIFIED_PA_PER_GAME = 3.1
QUALIFIED_IP_PER_GAME = 1.0


def team_games(total_gs: int, n_teams: int) -> float | None:
    """每場比賽每隊恰有一位先發投手：全聯盟先發數加總 ÷ 球隊數 = 每隊平均出賽數。"""
    return total_gs / n_teams if n_teams else None


def qualified_pa(games: float) -> float:
    return games * QUALIFIED_PA_PER_GAME


def qualified_ip(games: float) -> float:
    return games * QUALIFIED_IP_PER_GAME


def _div(num: float, den: float) -> float | None:
    return num / den if den else None


def outs_to_ip(outs: int) -> float:
    """出局數 → 局數（可計算用的真實數值，152 出局 = 50.666… 局）。"""
    return outs / 3


def ip_display(outs: int) -> str:
    """出局數 → 棒球慣用寫法（152 出局 = '50.2'）。"""
    return f"{outs // 3}.{outs % 3}"


# ---------------- 打者 ----------------

def avg(h: int, ab: int) -> float | None:
    return _div(h, ab)


def obp(h: int, bb: int, hbp: int, ab: int, sf: int) -> float | None:
    return _div(h + bb + hbp, ab + bb + hbp + sf)


def total_bases(h: int, b2: int, b3: int, hr: int) -> int:
    singles = h - b2 - b3 - hr
    return singles + 2 * b2 + 3 * b3 + 4 * hr


def slg(h: int, b2: int, b3: int, hr: int, ab: int) -> float | None:
    return _div(total_bases(h, b2, b3, hr), ab)


def ops(obp_value: float | None, slg_value: float | None) -> float | None:
    if obp_value is None or slg_value is None:
        return None
    return obp_value + slg_value


def iso(slg_value: float | None, avg_value: float | None) -> float | None:
    if slg_value is None or avg_value is None:
        return None
    return slg_value - avg_value


def bb_pct(bb: int, pa: int) -> float | None:
    return _div(bb, pa)


def k_pct(so: int, pa: int) -> float | None:
    return _div(so, pa)


def batting_babip(h: int, hr: int, ab: int, so: int, sf: int) -> float | None:
    return _div(h - hr, ab - so - hr + sf)


def ops_plus(obp_value: float | None, slg_value: float | None,
             lg_obp: float | None, lg_slg: float | None) -> float | None:
    """OPS+ = 100 × (OBP / 聯盟OBP + SLG / 聯盟SLG − 1)。100 為聯盟平均。

    未做球場校正：官網沒有公開球場因子，因此與官網公布的 OPS+ 會有差距（見 README）。
    """
    if None in (obp_value, slg_value) or not lg_obp or not lg_slg:
        return None
    return 100 * (obp_value / lg_obp + slg_value / lg_slg - 1)


def league_batting_totals(rows: list[Mapping[str, int]]) -> dict[str, float | None]:
    """全聯盟打者加總後算出聯盟 OBP、SLG（以加總計算，不是各球員比率的平均）。"""
    t = {k: sum(r[k] for r in rows) for k in ("AB", "H", "2B", "3B", "HR", "BB", "HBP", "SF")}
    return {"OBP": obp(t["H"], t["BB"], t["HBP"], t["AB"], t["SF"]),
            "SLG": slg(t["H"], t["2B"], t["3B"], t["HR"], t["AB"])}


def batting_metrics(s: Mapping[str, int], league: Mapping[str, float | None] | None = None) -> dict[str, float | None]:
    """s 需含 PA、AB、H、2B、3B、HR、BB、HBP、SO、SF；league 為 league_batting_totals 的結果（算 OPS+ 用）。"""
    a = avg(s["H"], s["AB"])
    o = obp(s["H"], s["BB"], s["HBP"], s["AB"], s["SF"])
    g = slg(s["H"], s["2B"], s["3B"], s["HR"], s["AB"])
    return {
        "AVG": a,
        "OBP": o,
        "SLG": g,
        "OPS": ops(o, g),
        "ISO": iso(g, a),
        "BB%": bb_pct(s["BB"], s["PA"]),
        "K%": k_pct(s["SO"], s["PA"]),
        "BABIP": batting_babip(s["H"], s["HR"], s["AB"], s["SO"], s["SF"]),
        "OPS+": ops_plus(o, g, league["OBP"], league["SLG"]) if league else None,
    }


# ---------------- 投手 ----------------
# 投手函式的局數參數一律為 ip（真實局數，可由 outs_to_ip 取得）

def era(er: int, ip: float) -> float | None:
    return _div(9 * er, ip)


def whip(bb: int, h: int, ip: float) -> float | None:
    return _div(bb + h, ip)


def k_per_9(so: int, ip: float) -> float | None:
    return _div(9 * so, ip)


def bb_per_9(bb: int, ip: float) -> float | None:
    return _div(9 * bb, ip)


def k_bb(so: int, bb: int) -> float | None:
    return _div(so, bb)


def pitching_babip(h: int, hr: int, bf: int, so: int, bb: int, hbp: int) -> float | None:
    """被打進場內的球中成為安打的比率。

    官網投手資料沒有「被打數」與「犧飛」，所以用面對打者數扣掉不會形成場內球的結果近似：
    場內球 ≈ BF − SO − BB − HBP − HR（犧短、犧飛、妨礙打擊仍包含在內，造成極小偏差）。
    """
    return _div(h - hr, bf - so - bb - hbp - hr)


def fip_core(hr: int, bb: int, hbp: int, so: int, ip: float) -> float | None:
    """(13×HR + 3×(BB+HBP) − 2×K) / IP，FIP 去掉常數的部分。"""
    return _div(13 * hr + 3 * (bb + hbp) - 2 * so, ip)


def fip_constant(league: Mapping[str, float]) -> float | None:
    """cFIP = 聯盟ERA − (13×HR + 3×(BB+HBP) − 2×K) / IP，全部用當季全聯盟加總計算。

    league 需含 ER、HR、BB、HBP、SO、IP（真實局數）。
    常數的作用是讓聯盟平均 FIP 等於聯盟平均 ERA，兩者才能放在同一尺度比較。
    """
    lg_era = era(league["ER"], league["IP"])
    core = fip_core(league["HR"], league["BB"], league["HBP"], league["SO"], league["IP"])
    if lg_era is None or core is None:
        return None
    return lg_era - core


def fip(hr: int, bb: int, hbp: int, so: int, ip: float, c_fip: float | None) -> float | None:
    core = fip_core(hr, bb, hbp, so, ip)
    if core is None or c_fip is None:
        return None
    return core + c_fip


def league_pitching_totals(rows: list[Mapping[str, int]]) -> dict[str, float]:
    """把全聯盟投手的原始數據加總，供 fip_constant 使用。rows 需含 IP_outs、ER、HR、BB、HBP、SO。"""
    totals = {k: sum(r[k] for r in rows) for k in ("ER", "HR", "BB", "HBP", "SO", "IP_outs")}
    totals["IP"] = outs_to_ip(totals.pop("IP_outs"))
    return totals


def era_plus(era_value: float | None, lg_era: float | None) -> float | None:
    """ERA+ = 100 × 聯盟ERA / 球員ERA。100 為聯盟平均，越高越好（ERA 越低，ERA+ 越高）。

    ERA 為 0 時無法計算（除以 0），回傳 None。未做球場校正，理由同 OPS+。
    """
    if not era_value or lg_era is None:
        return None
    return 100 * lg_era / era_value


def pitching_metrics(s: Mapping[str, int], c_fip: float | None,
                     lg_era: float | None = None) -> dict[str, float | None]:
    """s 需含 IP_outs、H、ER、HR、BB、HBP、SO、BF；c_fip 由 fip_constant 算出；
    lg_era 為聯盟 ERA（算 ERA+ 用，可由 league_pitching_totals 的 ER、IP 求得）。"""
    ip = outs_to_ip(s["IP_outs"])
    e = era(s["ER"], ip)
    return {
        "ERA": e,
        "ERA+": era_plus(e, lg_era),
        "WHIP": whip(s["BB"], s["H"], ip),
        "K/9": k_per_9(s["SO"], ip),
        "BB/9": bb_per_9(s["BB"], ip),
        "K/BB": k_bb(s["SO"], s["BB"]),
        "BABIP": pitching_babip(s["H"], s["HR"], s["BF"], s["SO"], s["BB"], s["HBP"]),
        "FIP": fip(s["HR"], s["BB"], s["HBP"], s["SO"], ip, c_fip),
    }
