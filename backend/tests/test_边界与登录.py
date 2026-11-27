import os
import tempfile

_tmp = tempfile.mkdtemp()
os.environ["数据目录"] = _tmp
os.environ["会话密钥"] = "test-lease-key"

import pytest
from fastapi.testclient import TestClient

from app import seed
from app.factory import create_app


@pytest.fixture()
def client():
    seed.初始化库()
    return TestClient(create_app())


def test_未登录拒api(client):
    r = client.get("/api/概览")
    assert r.status_code == 401


def test_登录与会话(client):
    r = client.post("/api/登录", json={"账号": "admin", "密码": "123456"})
    assert r.status_code == 200
    assert r.json().get("ok")
    r2 = client.get("/api/概览")
    assert r2.status_code == 200


def test_登录页文案(client):
    r = client.get("/login")
    assert r.status_code == 200
    body = r.text
    assert "登录" in body
    assert "密码" in body


def test_错误密码(client):
    r = client.post("/api/登录", json={"账号": "admin", "密码": "wrong"})
    assert r.status_code == 401


def test_租约单条路由可匹配(client):
    # 回归：中文路径段 + 花括号参数曾被 Starlette 当字面量，导致单条路由 404。
    client.post("/api/登录", json={"账号": "admin", "密码": "123456"})
    r = client.get("/api/租约/ls-active-01")
    assert r.status_code == 200
    assert r.json()["租约号"] == "ls-active-01"
    assert "分片键" in r.json()