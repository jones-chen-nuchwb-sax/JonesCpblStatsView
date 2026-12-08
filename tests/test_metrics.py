"""metrics.py 單元測試。

打者案例：陳傑憲 2026 一軍例行賽（官網數據），手算結果並與官網公布值交叉核對。
  PA 378, AB 323, H 104, 2B 8, 3B 3, HR 5, BB 47, HBP 0, SO 37, SF 5
投手案例：蔣銲 2026 一軍例行賽（官網數據）。
  IP 133.1（= 400 出局）, H 87, ER 22, HR 3, BB 43, HBP 7, SO 136, BF 533
FIP 案例使用自訂的小型聯盟數字，方便手算。
"""

import pytest

import metrics as m

BATTER = {"PA": 378, "AB": 323, "H": 104, "2B": 8, "3B": 3, "HR": 5,
          "BB": 47, "HBP": 0, "SO": 37, "SF": 5}
PITCHER = {"IP_outs": 400, "H": 87, "ER": 22, "HR": 3, "BB": 43, "HBP": 7, "SO": 136, "BF": 533}
IP = 400 / 3  # 133.333…


# ---------------- 局數換算 ----------------

def test_outs_to_ip():
    assert m.outs_to_ip(152) == pytest.approx(50 + 2 / 3)


def test_ip_display():
    assert m.ip_display(400) == "133.1"
    assert m.ip_display(6) == "2.0"


# ---------------- 打者 ----------------

def test_avg():
    # 104 / 323 = 0.32198…（官網 .322）
    assert m.avg(104, 323) == pytest.approx(0.321981, abs=1e-6)


def test_obp():
    # (104 + 47 + 0) / (323 + 47 + 0 + 5) = 151 / 375 = 0.402667（官網 .403）
    assert m.obp(104, 47, 0, 323, 5) == pytest.approx(151 / 375)


def test_total_bases_and_slg():
    # 一安 = 104 − 8 − 3 − 5 = 88；壘打 = 88 + 16 + 9 + 20 = 133（官網壘打數 133）
    assert m.total_bases(104, 8, 3, 5) == 133
    # 133 / 323 = 0.411765（官網 .412）
    assert m.slg(104, 8, 3, 5, 323) == pytest.approx(133 / 323)


def test_ops():
    # 151/375 + 133/323 = 0.402667 + 0.411765 = 0.814432（官網 0.815 是兩個已四捨五入值相加）
    assert m.ops(151 / 375, 133 / 323) == pytest.approx(0.814432, abs=1e-6)
    assert m.ops(None, 0.4) is None


def test_iso():
    # 0.411765 − 0.321981 = 0.089783
    assert m.iso(133 / 323, 104 / 323) == pytest.approx(29 / 323)


def test_bb_pct():
    # 47 / 378 = 0.124339
    # （官網 BB% 11.38 = 43/378，官網扣掉了 4 次故意四壞；本專案依需求以 BB 全數計算）
    assert m.bb_pct(47, 378) == pytest.approx(0.124339, abs=1e-6)


def test_k_pct():
    # 37 / 378 = 0.097884（官網 K% 9.79）
    assert m.k_pct(37, 378) == pytest.approx(0.097884, abs=1e-6)


def test_batting_babip():
    # (104 − 5) / (323 − 37 − 5 + 5) = 99 / 286 = 0.346154（官網 .346）
    assert m.batting_babip(104, 5, 323, 37, 5) == pytest.approx(99 / 286)


def test_batting_metrics_bundle():
    r = m.batting_metrics(BATTER)
    assert r["AVG"] == pytest.approx(104 / 323)
    assert r["OPS"] == pytest.approx(151 / 375 + 133 / 323)
    assert set(r) == {"AVG", "OBP", "SLG", "OPS", "ISO", "BB%", "K%", "BABIP", "OPS+"}
    assert r["OPS+"] is None  # 沒給聯盟數據時無法計算 OPS+


def test_ops_plus():
    # OBP .400、SLG .500，聯盟 OBP .320、SLG .400
    # 100 × (0.400/0.320 + 0.500/0.400 − 1) = 100 × (1.25 + 1.25 − 1) = 150
    assert m.ops_plus(0.400, 0.500, 0.320, 0.400) == pytest.approx(150)
    # 與聯盟平均相同 → 100
    assert m.ops_plus(0.320, 0.400, 0.320, 0.400) == pytest.approx(100)
    assert m.ops_plus(None, 0.5, 0.32, 0.4) is None


def test_league_batting_totals():
    # 兩位打者加總：AB 400、H 110、2B 20、3B 2、HR 10、BB 40、HBP 5、SF 5
    # 聯盟 OBP = (110 + 40 + 5) / (400 + 40 + 5 + 5) = 155 / 450
    # 一安 = 110 − 20 − 2 − 10 = 78；壘打 = 78 + 40 + 6 + 40 = 164；聯盟 SLG = 164 / 400
    rows = [{"AB": 300, "H": 90, "2B": 15, "3B": 2, "HR": 8, "BB": 30, "HBP": 3, "SF": 4},
            {"AB": 100, "H": 20, "2B": 5, "3B": 0, "HR": 2, "BB": 10, "HBP": 2, "SF": 1}]
    lg = m.league_batting_totals(rows)
    assert lg["OBP"] == pytest.approx(155 / 450)
    assert lg["SLG"] == pytest.approx(164 / 400)


def test_batting_metrics_with_league_ops_plus():
    # 陳傑憲 OBP 151/375、SLG 133/323，代入上例聯盟值
    # 100 × ((151/375)/(155/450) + (133/323)/(164/400) − 1)
    r = m.batting_metrics(BATTER, {"OBP": 155 / 450, "SLG": 164 / 400})
    expected = 100 * ((151 / 375) / (155 / 450) + (133 / 323) / (164 / 400) - 1)
    assert r["OPS+"] == pytest.approx(expected)


def test_zero_denominator_returns_none():
    r = m.batting_metrics({k: 0 for k in BATTER})
    assert all(v is None for v in r.values())


# ---------------- 投手 ----------------

def test_era():
    # 9 × 22 / 133.333 = 1.485（官網 1.49）
    assert m.era(22, IP) == pytest.approx(1.485)


def test_whip():
    # (43 + 87) / 133.333 = 0.975（官網 0.98）
    assert m.whip(43, 87, IP) == pytest.approx(0.975)


def test_k_per_9():
    # 9 × 136 / 133.333 = 9.18（官網 9.18）
    assert m.k_per_9(136, IP) == pytest.approx(9.18)


def test_bb_per_9():
    # 9 × 43 / 133.333 = 2.9025（官網 2.90）
    assert m.bb_per_9(43, IP) == pytest.approx(2.9025)


def test_k_bb():
    # 136 / 43 = 3.162791
    assert m.k_bb(136, 43) == pytest.approx(3.162791, abs=1e-6)
    assert m.k_bb(10, 0) is None


def test_pitching_babip():
    # 場內球 = 533 − 136 − 43 − 7 − 3 = 344；(87 − 3) / 344 = 0.244186
    # （官網 .246 使用被打數計算；本專案無被打數，以面對打者數近似，見 metrics.py 說明）
    assert m.pitching_babip(87, 3, 533, 136, 43, 7) == pytest.approx(84 / 344)


LEAGUE = {"ER": 400, "IP": 900.0, "HR": 90, "BB": 300, "HBP": 30, "SO": 800}


def test_fip_constant():
    # 聯盟 ERA = 9 × 400 / 900 = 4.0
    # (13×90 + 3×(300+30) − 2×800) / 900 = (1170 + 990 − 1600) / 900 = 560 / 900 = 0.622222
    # cFIP = 4.0 − 0.622222 = 3.377778
    assert m.fip_constant(LEAGUE) == pytest.approx(4.0 - 560 / 900)


def test_fip():
    # (13×10 + 3×(30+5) − 2×100) / 90 = (130 + 105 − 200) / 90 = 35 / 90 = 0.388889
    # FIP = 0.388889 + 3.377778 = 3.766667
    c = m.fip_constant(LEAGUE)
    assert m.fip(10, 30, 5, 100, 90.0, c) == pytest.approx(35 / 90 + 4.0 - 560 / 900)


def test_league_fip_equals_league_era():
    # cFIP 的定義保證：把整個聯盟當成一位投手時，FIP 恰好等於聯盟 ERA
    c = m.fip_constant(LEAGUE)
    assert m.fip(90, 300, 30, 800, 900.0, c) == pytest.approx(m.era(400, 900.0))


def test_league_pitching_totals():
    rows = [{"IP_outs": 300, "ER": 10, "HR": 2, "BB": 5, "HBP": 1, "SO": 20},
            {"IP_outs": 151, "ER": 4, "HR": 1, "BB": 3, "HBP": 0, "SO": 9}]
    t = m.league_pitching_totals(rows)
    assert t == {"ER": 14, "HR": 3, "BB": 8, "HBP": 1, "SO": 29, "IP": pytest.approx(451 / 3)}


def test_pitching_metrics_bundle():
    r = m.pitching_metrics(PITCHER, c_fip=3.0)
    # FIP 去常數部分：(13×3 + 3×(43+7) − 2×136) / 133.333 = −83 / 133.333 = −0.6225
    assert r["FIP"] == pytest.approx(-0.6225 + 3.0)
    assert r["ERA"] == pytest.approx(1.485)
    assert set(r) == {"ERA", "ERA+", "WHIP", "K/9", "BB/9", "K/BB", "BABIP", "FIP"}
    assert r["ERA+"] is None  # 沒給聯盟 ERA 時無法計算


def test_era_plus():
    # 聯盟 ERA 4.00、球員 ERA 2.00 → 100 × 4.00 / 2.00 = 200
    assert m.era_plus(2.00, 4.00) == pytest.approx(200)
    # 與聯盟平均相同 → 100
    assert m.era_plus(4.00, 4.00) == pytest.approx(100)
    # 蔣銲 ERA 1.485，代入聯盟 ERA 3.50 → 100 × 3.50 / 1.485 = 235.69
    assert m.era_plus(1.485, 3.50) == pytest.approx(235.690236, abs=1e-6)
    # ERA 為 0 無法計算
    assert m.era_plus(0.0, 4.00) is None


def test_pitching_metrics_with_league_era():
    r = m.pitching_metrics(PITCHER, c_fip=3.0, lg_era=3.50)
    assert r["ERA+"] == pytest.approx(100 * 3.50 / 1.485)


# ---------------- 門檻 ----------------

def test_team_games():
    # 2026：6 隊先發數加總 720 → 每隊 120 場
    assert m.team_games(720, 6) == 120
    assert m.team_games(0, 0) is None


def test_qualification_thresholds():
    # 120 場 × 3.1 = 372 打席；120 場 × 1.0 = 120 局
    assert m.qualified_pa(120) == pytest.approx(372)
    assert m.qualified_ip(120) == pytest.approx(120)
    # 90 場（早年賽程）× 3.1 = 279 打席
    assert m.qualified_pa(90) == pytest.approx(279)
