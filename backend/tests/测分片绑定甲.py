"""失败测甲：换分片键后正式租约仍续约成功（甲测先红）。

覆盖租约服务的绑定落册，以及续约服务、回收匣对分片键的核验：
分片键一经申领绑定，后续心跳续约与回收入匣携带异键必须拒绝。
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
from app.services import 回收, 续约, 租约, 说明
from tests._分片夹具 import _清分片册  # noqa: F401


def setup_module():
    seed.初始化库()


def test_申领即绑定分片键并留指纹():
    ev = 租约.申领(
        {
            "池键": "pool-compute",
            "租户": "team-shard-a",
            "分片键": "shard-alpha",
            "租期分钟": 60,
            "立即生效": True,
        }
    )
    assert ev["分片键"] == "shard-alpha"
    row = 说明.租约一条(ev["租约号"])
    assert row["分片键"] == "shard-alpha"

    绑定 = [
        r
        for r in 租约分片.切流册列表()
        if r["租约号"] == ev["租约号"] and r["类型"] == "绑定指纹"
    ]
    assert len(绑定) == 1
    assert 绑定[0]["分片键"] == "shard-alpha"
    assert 绑定[0]["指纹"]
    assert 绑定[0]["结果"] == "原键"


def test_换分片键续约必须拒绝且不得回刷():
    ev = 租约.申领(
        {
            "池键": "pool-compute",
            "租户": "team-shard-a2",
            "分片键": "shard-alpha",
            "租期分钟": 60,
            "立即生效": True,
        }
    )
    lid = ev["租约号"]

    ok = 续约.发心跳({"租约号": lid, "分片键": "shard-alpha", "延长分钟": 10})
    assert ok["结果"] == "成功"
    前次 = 说明.租约一条(lid)["续约次数"]

    with pytest.raises(ValueError):
        续约.发心跳({"租约号": lid, "分片键": "shard-beta", "延长分钟": 10})

    row = 说明.租约一条(lid)
    assert row["分片键"] == "shard-alpha"
    assert row["续约次数"] == 前次

    影子 = [
        r
        for r in 租约分片.切流册列表()
        if r["租约号"] == lid and r["类型"] == "换键影子"
    ]
    assert len(影子) == 1
    assert 影子[0]["原分片键"] == "shard-alpha"
    assert 影子[0]["新分片键"] == "shard-beta"
    assert 影子[0]["结果"] == "拒回刷"


def test_缺分片键续约必须拒绝():
    ev = 租约.申领(
        {
            "池键": "pool-storage",
            "租户": "team-shard-a3",
            "分片键": "shard-alpha",
            "租期分钟": 60,
            "立即生效": True,
        }
    )
    with pytest.raises(ValueError):
        续约.发心跳({"租约号": ev["租约号"], "延长分钟": 10})


def test_换分片键回收入匣必须拒绝():
    ev = 租约.申领(
        {
            "池键": "pool-net",
            "租户": "team-shard-a4",
            "分片键": "shard-alpha",
            "租期分钟": 60,
            "立即生效": True,
        }
    )
    lid = ev["租约号"]
    with pytest.raises(ValueError):
        回收.入匣({"租约号": lid, "分片键": "shard-other", "原因": "到期未续"})
    assert not [r for r in 说明.回收列表() if r["租约号"] == lid]

    ok = 回收.入匣({"租约号": lid, "分片键": "shard-alpha", "原因": "到期未续"})
    assert ok["状态"] == "待回收"
    assert ok["分片键"] == "shard-alpha"


def test_系统扫描回收同事务不锁库且带键入匣():
    import sqlite3

    from app.db import 库路径

    ev = 租约.申领(
        {
            "池键": "pool-db",
            "租户": "team-shard-scan",
            "分片键": "shard-scan",
            "租期分钟": 5,
            "立即生效": True,
        }
    )
    lid = ev["租约号"]
    c = sqlite3.connect(库路径)
    c.execute(
        "UPDATE 租约 SET 到期时刻='2000-01-01T00:00:00Z' WHERE 租约号=?", (lid,)
    )
    c.commit()
    c.close()

    处理 = 回收.扫描并入匣()
    命中 = [x for x in 处理 if x["租约号"] == lid]
    assert len(命中) == 1
    assert 命中[0]["分片键"] == "shard-scan"
    assert 说明.租约一条(lid)["状态"] == "已回收"
    assert 租约分片.占坑册列表() == []
