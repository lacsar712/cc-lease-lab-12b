#!/usr/bin/env python3
"""双会话脚本：两名操作员各持一个登录会话，用不同分片键并发碰同一租约。

预期（骨签：换分片键必须拒绝）：
- 原键会话心跳成功；异键会话返回 400 且续约次数不增加；
- 争用册各留一行（成功/拒绝），占坑册收尾为空；
- 互证报告出现换键影子，判定不对齐。

仅用标准库，默认打 http://127.0.0.1:8612（见 docker-compose），可用 --base 覆盖。
以 -I 运行：python -I 双会话_分片争用.py
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid


def 请求(base: str, method: str, path: str, cookie: str | None = None, body: dict | None = None):
    url = base + urllib.parse.quote(path, safe="/?=&")
    data = json.dumps(body or {}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={"Content-Type": "application/json"},
    )
    if cookie:
        req.add_header("Cookie", cookie)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            头 = resp.headers.get("Set-Cookie", "")
            return resp.status, json.loads(resp.read().decode("utf-8")), 头
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8")), ""


def 登录(base: str, 账号: str, 密码: str) -> str:
    状态, _, 头 = 请求(base, "POST", "/api/登录", body={"账号": 账号, "密码": 密码})
    assert 状态 == 200, f"登录失败 {状态}"
    return 头.split(";", 1)[0]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:8612")
    parser.add_argument("--账号", default="admin")
    parser.add_argument("--密码", default="123456")
    args = parser.parse_args()
    base = args.base.rstrip("/")

    会话甲 = 登录(base, args.账号, args.密码)
    会话乙 = 登录(base, args.账号, args.密码)

    lid = f"ls-dual-{uuid.uuid4().hex[:8]}"
    原键, 异键 = "shard-dual-alpha", "shard-dual-beta"
    状态, 租, _ = 请求(
        base, "POST", "/api/租约/申领", 会话甲,
        {"池键": "pool-compute", "租户": "dual-session", "分片键": 原键,
         "租期分钟": 60, "立即生效": True, "租约号": lid},
    )
    assert 状态 == 200, f"申领失败: {租}"
    print(f"[申领] {lid} 绑定 {原键}")

    def 打(会话, 键, 名):
        码, 报, _ = 请求(base, "POST", "/api/心跳", 会话,
                         {"租约号": lid, "分片键": 键, "延长分钟": 10})
        return 名, 键, 码, 报

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        结果 = list(pool.map(
            lambda f: f(),
            [lambda: 打(会话甲, 原键, "甲(原键)"), lambda: 打(会话乙, 异键, "乙(异键)")],
        ))

    成败 = {}
    for 名, 键, 码, 报 in 结果:
        print(f"[并发] {名} 键={键} HTTP {码} -> {报}")
        成败[键] = 码

    _, 租约详情, _ = 请求(base, "GET", f"/api/租约/{lid}", 会话甲)
    print(f"[核验] 主表分片键={租约详情['分片键']} 续约次数={租约详情['续约次数']}")
    assert 租约详情["分片键"] == 原键, "主表分片键被偷换"
    assert 租约详情["续约次数"] == 1, "异键不应产生续约"
    assert 成败[原键] == 200 and 成败[异键] == 400, "必须一成一拒"

    码, 台账, _ = 请求(base, "GET", "/api/分片台账", 会话甲)
    争用 = [r for r in 台账["争用册"] if r["租约号"] == lid]
    占坑 = [r for r in 台账["占坑册"] if r["租约号"] == lid]
    影子 = [r for r in 台账["切流册"] if r["租约号"] == lid and r["类型"] == "换键影子"]
    print(f"[争用册] {len(争用)} 行: {[(r['携带分片键'], r['结果']) for r in 争用]}")
    print(f"[占坑册] 残留 {len(占坑)} 行（应为 0）")
    print(f"[切流册] 换键影子 {len(影子)} 行，结果={[r['结果'] for r in 影子]}")
    assert len(争用) == 2 and not 占坑 and len(影子) == 1

    码, 报, _ = 请求(base, "POST", "/api/互证/跑", 会话甲, {})
    print(f"[互证] 换键影子数={报['换键影子数']} 对齐={报['是否全部对齐']} 非法={报['非法换键租约']}")
    assert 报["换键影子数"] >= 1 and 报["是否全部对齐"] is False
    assert lid in 报["非法换键租约"]

    print("双会话争用核验通过：原键唯一成功，异键拒绝，无互盖。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
