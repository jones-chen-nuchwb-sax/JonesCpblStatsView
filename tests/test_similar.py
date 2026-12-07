import pytest

import similar


def test_nearest_orders_by_standardized_distance():
    # 兩個指標尺度差 100 倍；標準化後 b 與 a 在兩軸都只差 1 個單位距離，c 差很多
    cands = {
        "a": {"x": 0.0, "y": 0.0},
        "b": {"x": 1.0, "y": 100.0},
        "c": {"x": 3.0, "y": 300.0},
        "d": {"x": 0.0, "y": None},  # 有指標無法計算 → 排除
    }
    result = similar.nearest("a", cands, ["x", "y"], k=5)
    assert [pid for pid, _ in result] == ["b", "c"]
    # 標準化：x 平均 4/3、標準差 √(14/9)=1.2472；a→b 每軸差 1/1.2472，距離 = √2/1.2472 = 1.1339
    assert result[0][1] == pytest.approx(2 ** 0.5 / (14 / 9) ** 0.5)


def test_nearest_target_missing():
    assert similar.nearest("z", {"a": {"x": 1.0}}, ["x"], 3) == []
