"""争用失败测丙：两路同时用不同分片键碰同一租约（本支同样见红）。

两名操作员同时以不同分片键打同一租约，占坑册必须串行化、
争用册必须各留一行：原键者唯一成功，异键者拒绝，禁止双成功互盖。
"""

import os
import tempfile
import threading
from pathlib import Path

_tmp = tempfile.mkdtemp()
os.environ["数据目录"] = _tmp
os.environ["夹具目录"] = str(Path(__file__).resolve().parents[2] / "fixtures")

from app import seed
from app.modules import 租约分片
from app.services import 续约, 租约, 说明
from tests._分片夹具 import _清分片册  # noqa: F401


def setup_module():
    seed.初始化库()


def test_两路异键并发只有一路成功且各留争用行():
    ev = 租约.申领(
        {
            "池键": "pool-compute",
            "租户": "team-shard-c",
            "分片键": "shard-alpha",
            "租期分钟": 60,
            "立即生效": True,
        }
    )
    lid = ev["租约号"]
    出发 = threading.Barrier(2)
    结果 = {}

    def 原键操作员():
        出发.wait()
        try:
            结果["原键"] = 续约.发心跳(
                {"租约号": lid, "分片键": "shard-alpha", "延长分钟": 10}
            )
        except ValueError as e:
            结果["原键"] = e

    def 异键操作员():
        出发.wait()
        try:
            结果["异键"] = 续约.发心跳(
                {"租约号": lid, "分片键": "shard-beta", "延长分钟": 10}
            )
        except ValueError as e:
            结果["异键"] = e

    t1 = threading.Thread(target=原键操作员)
    t2 = threading.Thread(target=异键操作员)
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    assert isinstance(结果["原键"], dict)
    assert 结果["原键"]["结果"] == "成功"
    assert isinstance(结果["异键"], ValueError)

    row = 说明.租约一条(lid)
    assert row["分片键"] == "shard-alpha"
    assert row["续约次数"] == 1

    争用 = [r for r in 租约分片.争用册列表() if r["租约号"] == lid]
    assert len(争用) == 2, "两路操作员必须各自留下一行争用记录"
    assert {r["携带分片键"] for r in 争用} == {"shard-alpha", "shard-beta"}
    结局 = {r["结果"]: r["携带分片键"] for r in 争用}
    assert 结局["成功"] == "shard-alpha"
    assert 结局["拒绝"] == "shard-beta"

    占坑 = [r for r in 租约分片.占坑册列表() if r["租约号"] == lid]
    assert 占坑 == [], "关键段结束后占坑必须释放"

    影子 = [
        r
        for r in 租约分片.切流册列表()
        if r["租约号"] == lid and r["类型"] == "换键影子"
    ]
    assert len(影子) == 1
    assert 影子[0]["新分片键"] == "shard-beta"


def test_重复争用仍然串行不互盖():
    ev = 租约.申领(
        {
            "池键": "pool-storage",
            "租户": "team-shard-c2",
            "分片键": "shard-one",
            "租期分钟": 60,
            "立即生效": True,
        }
    )
    lid = ev["租约号"]
    出发 = threading.Barrier(2)
    结果 = {}

    def 打(key, 名字):
        出发.wait()
        try:
            结果[名字] = 续约.发心跳(
                {"租约号": lid, "分片键": key, "延长分钟": 10}
            )
        except ValueError as e:
            结果[名字] = e

    t1 = threading.Thread(target=打, args=("shard-one", "甲"))
    t2 = threading.Thread(target=打, args=("shard-two", "乙"))
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    成功 = [v for v in 结果.values() if isinstance(v, dict)]
    拒绝 = [v for v in 结果.values() if isinstance(v, ValueError)]
    assert len(成功) == 1 and len(拒绝) == 1
    assert 说明.租约一条(lid)["续约次数"] == 1
