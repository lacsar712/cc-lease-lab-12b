"""租约分片策略：申领即绑死分片键，换键影子入旁路切流册、拒回刷。

工程形态（裁定）：
- 切流双写：绑定瞬间写「绑定指纹」入旁路切流册；换键尝试只留「换键影子」，
  结果一律「拒回刷」，绝不 UPDATE 主表分片键。
- 读集合分叉：原键轨读租约/心跳/回收主表；新键轨只落在切流册与争用册，
  两套引用面各自独立，禁止合成一个对账口（互证另走独立查询）。
- 占坑册 + 争用册：续约/回收关键段 BEGIN IMMEDIATE 占坑串行化，
  两路操作员各自在争用册留一行，原键放行、异键拒绝，杜绝双成功互盖。
"""

from __future__ import annotations

import hashlib
import sqlite3
import time
import uuid
from contextlib import contextmanager

from app.db import 连接
from app.services import 校验, 说明

_占坑重试 = 40
_占坑间隔 = 0.025


def 分片统计() -> dict:
    rows = 说明.资源池列表()
    return {r["池键"]: 说明.租约列表().__len__() for r in rows}


def 指纹(租约号: str, 分片键: str) -> str:
    return hashlib.sha256(f"{租约号}|{分片键}".encode("utf-8")).hexdigest()


def 记绑定指纹(conn, 租约号: str, 池键: str, 分片键: str) -> None:
    conn.execute(
        """INSERT INTO 旁路切流册
               (时刻,租约号,类型,池键,原分片键,新分片键,分片键,指纹,来源,结果,详情)
           VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
        (
            校验.此刻(),
            租约号,
            "绑定指纹",
            池键,
            分片键,
            "",
            分片键,
            指纹(租约号, 分片键),
            "租约台",
            "原键",
            "申领绑定，一经绑定不得偷换",
        ),
    )


def 记换键影子(conn, 租约号: str, 原分片键: str, 新分片键: str, 来源: str) -> None:
    conn.execute(
        """INSERT INTO 旁路切流册
               (时刻,租约号,类型,池键,原分片键,新分片键,分片键,指纹,来源,结果,详情)
           VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
        (
            校验.此刻(),
            租约号,
            "换键影子",
            "",
            原分片键,
            新分片键,
            "",
            "",
            来源,
            "拒回刷",
            "换键影子只读归档，不回刷主表",
        ),
    )


def 记争用(
    conn,
    租约号: str,
    携带分片键: str,
    绑定分片键: str,
    来源: str,
    结果: str,
    详情: str = "",
) -> None:
    conn.execute(
        """INSERT INTO 争用册(时刻,租约号,携带分片键,绑定分片键,来源,结果,详情)
           VALUES (?,?,?,?,?,?,?)""",
        (校验.此刻(), 租约号, 携带分片键, 绑定分片键, 来源, 结果, 详情),
    )


def 核验(
    conn,
    租约号: str,
    携带分片键: str,
    绑定分片键: str,
    来源: str,
) -> bool:
    """关键段内核验：原键（或旧数据空绑空携）放行，异键写影子+争用并判否。

    调用方拿到 False 后必须在同一连接提交留痕再抛错，业务更新不得落库。
    """
    携带 = str(携带分片键 or "").strip()
    绑定 = str(绑定分片键 or "").strip()
    if 携带 and 携带 != 绑定:
        记换键影子(conn, 租约号, 绑定, 携带, 来源)
        记争用(conn, 租约号, 携带, 绑定, 来源, "拒绝", "分片键与绑定指纹不一致")
        return False
    return True


@contextmanager
def 占坑(租约号: str, 来源: str = ""):
    """关键段占坑：BEGIN IMMEDIATE 串行化同租约上的并发操作。

    撞坑时排队等待重试而非直接失败，确保同租约的多步操作（如入匣后标记回收）
    与并发心跳都能串行完成，最终仍抢不到才回拒。
    """
    conn = 连接()
    conn.execute("PRAGMA busy_timeout=5000")
    for 次 in range(_占坑重试 + 1):
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute(
                "INSERT INTO 占坑册(租约号,占坑时,持有方) VALUES (?,?,?)",
                (租约号, 校验.此刻(), f"{来源}-{uuid.uuid4().hex[:6]}"),
            )
            break
        except sqlite3.IntegrityError:
            conn.rollback()
            if 次 == _占坑重试:
                conn.close()
                raise ValueError("租约正被其他操作员占用，请稍后重试")
            time.sleep(_占坑间隔)
    else:  # pragma: no cover - 防御性分支
        conn.close()
        raise ValueError("租约占坑失败，请稍后重试")
    try:
        yield conn
    except BaseException:
        # 业务异常（无未提交事务）整体回滚；拒绝分支已自行 commit 留痕，
        # in_transaction 为假，仅需在下方清理占坑行。无论哪条路都必须重抛。
        if conn.in_transaction:
            conn.rollback()
        conn.execute("DELETE FROM 占坑册 WHERE 租约号=?", (租约号,))
        conn.commit()
        conn.close()
        raise
    conn.execute("DELETE FROM 占坑册 WHERE 租约号=?", (租约号,))
    conn.commit()
    conn.close()


def 切流册列表() -> list:
    conn = 连接()
    try:
        return [
            dict(r)
            for r in conn.execute("SELECT * FROM 旁路切流册 ORDER BY 编号 DESC").fetchall()
        ]
    finally:
        conn.close()


def 争用册列表() -> list:
    conn = 连接()
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM 争用册 ORDER BY 编号 DESC").fetchall()]
    finally:
        conn.close()


def 占坑册列表() -> list:
    conn = 连接()
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM 占坑册 ORDER BY 占坑时").fetchall()]
    finally:
        conn.close()
