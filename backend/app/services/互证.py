from __future__ import annotations

from app.db import 连接
from app.services import 校验


def 跑一次() -> dict:
    conn = 连接()
    try:
        租约总数 = conn.execute("SELECT COUNT(*) FROM 租约").fetchone()[0]
        生效 = conn.execute(
            "SELECT COUNT(*) FROM 租约 WHERE 状态 IN ('生效中','已续约')"
        ).fetchone()[0]
        待回收 = conn.execute("SELECT COUNT(*) FROM 回收匣 WHERE 状态='待回收'").fetchone()[0]
        池已占合计 = conn.execute("SELECT COALESCE(SUM(已占),0) FROM 资源池").fetchone()[0]
        占用按租约 = conn.execute(
            "SELECT COUNT(*) FROM 租约 WHERE 状态 IN ('生效中','已续约','待生效')"
        ).fetchone()[0]
        差异 = []
        if int(池已占合计) != int(占用按租约):
            差异.append(f"池已占合计 {池已占合计} 与未回收租约数 {占用按租约} 不一致")
        禁用池租约 = conn.execute(
            """SELECT l.租约号 FROM 租约 l JOIN 资源池 p ON l.池键=p.池键
               WHERE p.启用=0 AND l.状态 IN ('生效中','已续约')"""
        ).fetchall()
        if 禁用池租约:
            差异.append(
                "禁用池仍有生效租约: " + ",".join(r["租约号"] for r in 禁用池租约)
            )
        待生效过期 = conn.execute(
            """SELECT 租约号 FROM 租约 WHERE 状态='待生效'
               AND 到期时刻 < datetime('now')"""
        ).fetchall()
        if 待生效过期:
            差异.append("待生效但已过期: " + ",".join(r["租约号"] for r in 待生效过期))

        # 读集合分叉：原键轨读租约主表，新键轨只读切流册影子，两轨不合成一个对账口。
        合法绑定租约 = [
            dict(r)
            for r in conn.execute(
                "SELECT 租约号, 池键, 分片键 FROM 租约 ORDER BY 租约号"
            ).fetchall()
        ]
        换键影子明细 = [
            dict(r)
            for r in conn.execute(
                """SELECT 编号, 时刻, 租约号, 原分片键, 新分片键, 来源, 结果
                   FROM 旁路切流册 WHERE 类型='换键影子' ORDER BY 编号 DESC"""
            ).fetchall()
        ]
        非法换键租约 = sorted({r["租约号"] for r in 换键影子明细})
        if 换键影子明细:
            差异.append(
                "检测到换键影子（一律非法，不回刷主表）: "
                + ",".join(
                    f"{r['租约号']}[{r['原分片键']}→{r['新分片键']}]"
                    for r in 换键影子明细
                )
            )

        对齐 = len(差异) == 0
        结论 = "租账互证通过" if 对齐 else "租账互证发现差异"
        摘要 = "；".join(差异) if 差异 else "资源池占用与租约台账一致"
        时刻 = 校验.此刻()
        conn.execute(
            """INSERT INTO 互证报告
                   (时刻,结论,差异摘要,租约总数,生效中数,待回收数,池已占合计,换键影子数,是否对齐)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (时刻, 结论, 摘要, 租约总数, 生效, 待回收, 池已占合计, len(换键影子明细), 1 if 对齐 else 0),
        )
        报告号 = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        conn.execute(
            "INSERT INTO 操作留痕(时刻,操作,详情) VALUES (?,?,?)",
            (时刻, "跑租账互证", 摘要),
        )
        conn.commit()
        return {
            "报告号": 报告号,
            "时刻": 时刻,
            "结论": 结论,
            "差异摘要": 摘要,
            "差异明细": 差异,
            "是否全部对齐": 对齐,
            "租约总数": 租约总数,
            "生效中数": 生效,
            "待回收数": 待回收,
            "池已占合计": 池已占合计,
            "按租约计占用": 占用按租约,
            "换键影子数": len(换键影子明细),
            "非法换键租约": 非法换键租约,
            "合法绑定租约": 合法绑定租约,
            "换键影子明细": 换键影子明细,
        }
    finally:
        conn.close()
