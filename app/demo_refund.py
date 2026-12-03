"""临时库演示退款申请；不会改动已有数据库。"""

import json
import tempfile
from pathlib import Path

from app.db import PROJECT_ROOT, get_connection
from app.load_fixture import load_fixture
from app.session import create_session, prepare_refund, confirm_operation
from app.tools import get_refund


def main():
    fixture = json.loads((PROJECT_ROOT / "evaluation" / "fixtures.json").read_text(encoding="utf-8-sig"))
    with tempfile.TemporaryDirectory() as directory:
        db = Path(directory) / "refund.db"
        load_fixture(fixture, db)
        session = create_session("U001")
        print("1. 为最早一笔 C001 申请：", prepare_refund(session, "C001", "重复扣费", db))
        response = prepare_refund(session, "C002", "重复扣费", db)
        print("2. 为第二笔 C002 准备申请：", response["reply"])
        confirmation_id = response["ui_action"]["confirmation_id"]
        result = confirm_operation(session, confirmation_id, db)
        print("3. 模拟点击确认：", json.dumps(result, ensure_ascii=False))
        replay = confirm_operation(session, confirmation_id, db)
        print("4. 重复确认返回同一申请：", result == replay)
        query = get_refund({
            "request_id": "query", "actor_id": "U001", "tool": "get_refund",
            "arguments": {"refund_id": result["data"]["refund_id"]},
        }, db)
        print("5. 查询申请状态：", query["data"]["status"])
        connection = get_connection(db)
        try:
            print("6. C002 扣费状态仍为：", connection.execute(
                "SELECT status FROM charges WHERE charge_id = 'C002'"
            ).fetchone()[0])
        finally:
            connection.close()
        print("7. 换新请求重复申请：", prepare_refund(session, "C002", "重复扣费", db)["code"])


if __name__ == "__main__":
    main()
