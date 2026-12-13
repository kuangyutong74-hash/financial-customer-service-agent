"""临时库演示人工工单准备、确认、重放和查询。"""

import json
import tempfile
from pathlib import Path

from app.db import PROJECT_ROOT, get_connection
from app.load_fixture import load_fixture
from app.session import create_session, prepare_ticket, confirm_operation
from app.tools import get_ticket


def main():
    fixture = json.loads((PROJECT_ROOT / "evaluation" / "fixtures.json").read_text(encoding="utf-8-sig"))
    with tempfile.TemporaryDirectory() as directory:
        db = Path(directory) / "tickets.db"
        load_fixture(fixture, db)
        session = create_session("U001")
        response = prepare_ticket(
            session, "billing", "用户请求核查扣费 C001",
            ["用户描述：对扣费有疑问", "查询记录：C001 状态为 paid"],
            ["核查扣费原因并反馈用户"], db,
        )
        print("1. 待确认内容：", response["reply"])
        print("2. 尚未创建，工单号为：", session["handoff"]["ticket_id"])
        confirmation_id = response["ui_action"]["confirmation_id"]
        result = confirm_operation(session, confirmation_id, db)
        print("3. 模拟点击确认：", json.dumps(result, ensure_ascii=False))
        print("4. 重复确认返回原结果：", confirm_operation(session, confirmation_id, db) == result)
        query = {
            "request_id": "ticket-query", "actor_id": "U001", "tool": "get_ticket",
            "arguments": {"ticket_id": result["data"]["ticket_id"]},
        }
        print("5. 查询工单：", get_ticket(query, db)["data"])
        connection = get_connection(db)
        try:
            print("6. 数据库工单数：", connection.execute("SELECT COUNT(*) FROM tickets").fetchone()[0])
        finally:
            connection.close()


if __name__ == "__main__":
    main()
