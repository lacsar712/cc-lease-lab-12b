from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from app.modules import 租约分片
from app.services import 校验, 说明


def _留痕(conn, 操作, 租约号, 详情=""):
    conn.execute(
        "INSERT INTO 操作留痕(时刻,操作,租约号,详情) VALUES (?,?,?,?)",
        (校验.此刻(), 操作, 租约号, 详情),
    )


def _默认延长分钟() -> int:
    规 = 说明.租账规()
    try:
        return max(5, int(规.get("默认租期分钟", "120")))
    except ValueError:
        return 120


def 发心跳(body: dict) -> dict:
    租约号 = 校验.租约号(body.get("租约号"))
    携带分片 = 校验.分片键(body.get("分片键"))
    模拟失败 = bool(body.get("模拟失败"))
    来源 = "续约心跳"

    # 占坑册串行化：两路操作员同时碰同一租约，第二路在此排队或被拒。
    with 租约分片.占坑(租约号, 来源) as conn:
        row = conn.execute("SELECT * FROM 租约 WHERE 租约号=?", (租约号,)).fetchone()
        if not row:
            raise ValueError("无此租约")
        绑定分片 = row["分片键"]
        if 绑定分片 and not 携带分片:
            raise ValueError("缺少分片键，续约必须携带申领时绑定的分片键")
        if not 租约分片.核验(conn, 租约号, 携带分片, 绑定分片, 来源):
            # 换键影子与争用拒绝行已在核验中写入，先提交留痕再拒绝，主表不动。
            conn.commit()
            raise ValueError("分片键与申领绑定不一致，换键续约已拒绝")
        if 携带分片:
            租约分片.记争用(
                conn, 租约号, 携带分片, 绑定分片, 来源, "成功", "原键核验通过"
            )
        if row["状态"] not in ("生效中", "已续约", "待生效"):
            raise ValueError("当前状态不可心跳")
        if row["状态"] == "待生效":
            raise ValueError("请先激活租约再发心跳")
        心跳号 = f"hb-{uuid.uuid4().hex[:8]}"
        结果 = "失败" if 模拟失败 else "成功"
        延迟 = int(body.get("延迟毫秒") or 35)
        说明文 = str(body.get("说明") or "页面手动心跳")
        conn.execute(
            """INSERT INTO 心跳(心跳号,租约号,时刻,结果,延迟毫秒,说明) VALUES (?,?,?,?,?,?)""",
            (心跳号, 租约号, 校验.此刻(), 结果, 延迟, 说明文),
        )
        回报 = {"心跳号": 心跳号, "租约号": 租约号, "结果": 结果}
        if 结果 == "成功":
            延长 = int(body.get("延长分钟") or _默认延长分钟() // 4)
            延长 = 校验.正整数("延长分钟", 延长, 下限=1, 上限=24 * 60)
            新到期 = datetime.now(timezone.utc) + timedelta(minutes=延长)
            iso = 新到期.strftime("%Y-%m-%dT%H:%M:%SZ")
            conn.execute(
                """UPDATE 租约 SET 状态='已续约', 到期时刻=?, 续约次数=续约次数+1, 更新时=?
                   WHERE 租约号=?""",
                (iso, 校验.此刻(), 租约号),
            )
            回报["新到期时刻"] = iso
            回报["状态"] = "已续约"
        else:
            回报["状态"] = row["状态"]
        _留痕(conn, "心跳续约", 租约号, f"{结果}|分片键={携带分片 or '(空)'}")
        return 回报


def 批量心跳(租约号列表: list[str]) -> list:
    out = []
    for lid in 租约号列表:
        try:
            out.append(发心跳({"租约号": lid}))
        except ValueError as e:
            out.append({"租约号": lid, "错误": str(e)})
    return out


def 最近失败次数(租约号: str, 窗口: int = 5) -> int:
    from app.db import 连接

    conn = 连接()
    try:
        rows = conn.execute(
            "SELECT 结果 FROM 心跳 WHERE 租约号=? ORDER BY 时刻 DESC LIMIT ?",
            (租约号, 窗口),
        ).fetchall()
        return sum(1 for r in rows if r["结果"] != "成功")
    finally:
        conn.close()
