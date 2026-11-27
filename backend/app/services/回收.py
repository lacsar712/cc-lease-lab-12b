from __future__ import annotations

import uuid

from app.db import 连接
from app.modules import 租约分片
from app.services import 租约, 校验, 说明


def _留痕(conn, 操作, 租约号="", 详情=""):
    conn.execute(
        "INSERT INTO 操作留痕(时刻,操作,租约号,详情) VALUES (?,?,?,?)",
        (校验.此刻(), 操作, 租约号, 详情),
    )


def 入匣(body: dict, _系统: bool = False, _conn=None) -> dict:
    租约号 = 校验.租约号(body.get("租约号"))
    原因 = str(body.get("原因") or "到期未续")
    携带分片 = 校验.分片键(body.get("分片键"))
    来源 = "回收扫描" if _系统 else "回收匣"
    row = 说明.租约一条(租约号)
    if not row:
        raise ValueError("无此租约")
    回收号 = str(body.get("回收号") or f"rc-{uuid.uuid4().hex[:8]}")

    # 系统扫描已在外部占坑关键段内（_conn），直接复用；操作员通道自行占坑。
    if _conn is not None:
        return _入匣写(_conn, 租约号, 回收号, 原因, 携带分片, 来源, _系统)

    # 占坑关键段：回收与续约同租约串行，分片键核验与入匣同事务。
    with 租约分片.占坑(租约号, 来源) as conn:
        return _入匣写(conn, 租约号, 回收号, 原因, 携带分片, 来源, _系统)


def _入匣写(conn, 租约号, 回收号, 原因, 携带分片, 来源, _系统) -> dict:
    cur = conn.execute("SELECT * FROM 租约 WHERE 租约号=?", (租约号,)).fetchone()
    绑定分片 = cur["分片键"]
    if not _系统:
        if 绑定分片 and not 携带分片:
            raise ValueError("缺少分片键，回收必须携带申领时绑定的分片键")
        if not 租约分片.核验(conn, 租约号, 携带分片, 绑定分片, 来源):
            conn.commit()
            raise ValueError("分片键与申领绑定不一致，换键回收已拒绝")
        if 携带分片:
            租约分片.记争用(
                conn, 租约号, 携带分片, 绑定分片, 来源, "成功", "原键核验通过"
            )

    已有 = conn.execute(
        "SELECT 回收号 FROM 回收匣 WHERE 租约号=? AND 状态='待回收'", (租约号,)
    ).fetchone()
    if 已有:
        return dict(
            conn.execute(
                "SELECT * FROM 回收匣 WHERE 回收号=?", (已有["回收号"],)
            ).fetchone()
        )
    conn.execute(
        """INSERT INTO 回收匣(回收号,租约号,池键,租户,分片键,原因,状态,入匣时,处置时)
           VALUES (?,?,?,?,?,?,?,?,?)""",
        (
            回收号,
            租约号,
            cur["池键"],
            cur["租户"],
            绑定分片,
            原因,
            "待回收",
            校验.此刻(),
            "",
        ),
    )
    _留痕(conn, "租约入回收匣", 租约号, f"{原因}|分片键={绑定分片 or '(空)'}")
    return dict(
        conn.execute("SELECT * FROM 回收匣 WHERE 回收号=?", (回收号,)).fetchone()
    )


def 确认回收(回收号: str) -> dict:
    conn = 连接()
    try:
        row = conn.execute("SELECT * FROM 回收匣 WHERE 回收号=?", (回收号,)).fetchone()
        if not row:
            raise ValueError("无此回收记录")
        if row["状态"] != "待回收":
            raise ValueError("仅待回收可确认")
        conn.execute(
            "UPDATE 回收匣 SET 状态='已回收', 处置时=? WHERE 回收号=?",
            (校验.此刻(), 回收号),
        )
        租约.标记回收(row["租约号"])
        _留痕(conn, "确认回收", row["租约号"], 回收号)
        conn.commit()
        return dict(conn.execute("SELECT * FROM 回收匣 WHERE 回收号=?", (回收号,)).fetchone())
    finally:
        conn.close()


def 作废(回收号: str, 原因: str = "误回收") -> dict:
    conn = 连接()
    try:
        row = conn.execute("SELECT * FROM 回收匣 WHERE 回收号=?", (回收号,)).fetchone()
        if not row:
            raise ValueError("无此回收记录")
        if row["状态"] != "待回收":
            raise ValueError("仅待回收可作废")
        conn.execute(
            "UPDATE 回收匣 SET 状态='已作废', 处置时=?, 原因=? WHERE 回收号=?",
            (校验.此刻(), 原因, 回收号),
        )
        _留痕(conn, "回收作废", row["租约号"], 原因)
        conn.commit()
        return dict(conn.execute("SELECT * FROM 回收匣 WHERE 回收号=?", (回收号,)).fetchone())
    finally:
        conn.close()


def 扫描并入匣() -> list:
    return 租约.扫描逾期()
