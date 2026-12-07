"""相似球員：把進階數據 z-score 標準化後組成數值向量，以歐氏距離找最近鄰。

為什麼標準化：各指標尺度差很多（K/9 約 5~12，BABIP 約 0.25~0.35），
不標準化的話距離幾乎只由數值大的指標決定。z-score 讓每個指標以「離聯盟平均幾個標準差」衡量。

為什麼不放 OPS：OPS = OBP + SLG，兩者都已是特徵，再放 OPS 等於重複計權。
"""

from __future__ import annotations

import numpy as np

BATTING_FEATURES = ["AVG", "OBP", "SLG", "ISO", "BB%", "K%", "BABIP"]
PITCHING_FEATURES = ["ERA", "FIP", "WHIP", "K/9", "BB/9", "BABIP"]

# 樣本太小時比率數據雜訊極大（1 打數 1 安打 = AVG 1.000），只拿有一定樣本的球員當比較對象
MIN_PA = 100
MIN_IP = 30


def nearest(target_id: str, candidates: dict[str, dict[str, float | None]],
            features: list[str], k: int) -> list[tuple[str, float]]:
    """candidates：{player_id: 進階數據 dict}，需包含 target_id。回傳 [(player_id, 距離)]，由近到遠。"""
    ids = [pid for pid, m in candidates.items() if all(m.get(f) is not None for f in features)]
    if target_id not in ids:
        return []
    x = np.array([[candidates[pid][f] for f in features] for pid in ids], dtype=float)
    std = x.std(axis=0)
    std[std == 0] = 1.0  # 全員同值的指標不影響距離，也避免除以 0
    z = (x - x.mean(axis=0)) / std
    t = ids.index(target_id)
    dist = np.linalg.norm(z - z[t], axis=1)
    order = [i for i in np.argsort(dist) if i != t][:k]
    return [(ids[i], float(dist[i])) for i in order]
