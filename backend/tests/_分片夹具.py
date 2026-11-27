"""分片绑定三测共用：每用例清表，保证切流册/争用册计数不跨用例累积。"""

import pytest

from app.db import 连接


@pytest.fixture(autouse=True)
def _清分片册():
    conn = 连接()
    try:
        for 表 in ("旁路切流册", "争用册", "占坑册", "心跳", "回收匣", "租约", "互证报告"):
            conn.execute(f"DELETE FROM {表}")
        conn.commit()
    finally:
        conn.close()
    yield
