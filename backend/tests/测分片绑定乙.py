"""失败测乙：互证把换键影子误标成原键合法（乙测再红）。

互证服务必须走独立读集合：旁路切流册里的换键影子不得与原键轨混用，
凡影子一律判为非法换键并在报告中显形，原键合法续约仍须对齐通过。
"""

import os
import tempfile
from pathlib import Path

_tmp = tempfile.mkdtemp()
os.environ["数据目录"] = _tmp
os.environ["夹具目录"] = str(Path(__file__).resolve().parents[2] / "fixtures")

import pytest

from app import seed
from app.modules import 租约分片
from app.services import 互证, 续约, 租约
from tests._分片夹具 import _清分片册  # noqa: F401


def setup_module():
    seed.初始化库()


def test_互证把换键影子判非法而非原键合法():
    ev = 租约.申领(
        {
            "池键": "pool-compute",
            "租户": "team-shard-b",
            "分片键": "shard-alpha",
            "租期分钟": 60,
            "立即生效": True,
        }
    )
    lid = ev["租约号"]
    续约.发心跳({"租约号": lid, "分片键": "shard-alpha", "延长分钟": 10})

    with pytest.raises(ValueError):
        续约.发心跳({"租约号": lid, "分片键": "shard-beta", "延长分钟": 10})

    影子 = [
        r
        for r in 租约分片.切流册列表()
        if r["租约号"] == lid and r["类型"] == "换键影子"
    ]
    assert len(影子) == 1

    报 = 互证.跑一次()
    明细 = 报["差异明细"]
    命中 = [d for d in 明细 if lid in str(d) and "换键" in str(d)]
    assert 命中, "换键影子必须在互证报告中显形"
    assert 报["换键影子数"] == 1
    assert 报["非法换键租约"] == [lid]
    assert 报["是否全部对齐"] is False


def test_互证读集合分叉不混用影子():
    ev = 租约.申领(
        {
            "池键": "pool-storage",
            "租户": "team-shard-b2",
            "分片键": "shard-gamma",
            "租期分钟": 60,
            "立即生效": True,
        }
    )
    lid = ev["租约号"]
    续约.发心跳({"租约号": lid, "分片键": "shard-gamma", "延长分钟": 10})
    with pytest.raises(ValueError):
        续约.发心跳({"租约号": lid, "分片键": "shard-delta", "延长分钟": 10})

    from app.services import 说明

    assert 说明.租约一条(lid)["分片键"] == "shard-gamma"

    报 = 互证.跑一次()
    assert lid in 报["非法换键租约"]

    主轨 = {x["租约号"]: x["分片键"] for x in 报["合法绑定租约"]}
    assert 主轨[lid] == "shard-gamma"

    影轨 = [x for x in 报["换键影子明细"] if x["租约号"] == lid]
    assert len(影轨) == 1
    assert 影轨[0]["原分片键"] == "shard-gamma"
    assert 影轨[0]["新分片键"] == "shard-delta"
    assert all(set(x.keys()) >= {"租约号", "分片键"} for x in 报["合法绑定租约"])
