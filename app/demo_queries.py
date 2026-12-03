"""使用临时数据库演示业务查询和跨用户访问限制。"""

import json
import tempfile
import uuid
from pathlib import Path

from app.db import PROJECT_ROOT
from app.load_fixture import load_fixture
from app.tools import get_refund, get_ticket, list_charges


def main():
    fixture = json.loads(
        (PROJECT_ROOT / "evaluation" / "extended_fixtures.json").read_text(encoding="utf-8-sig")
    )
    with tempfile.TemporaryDirectory() as directory:
        db_path = Path(directory) / "queries.db"
        load_fixture(fixture, db_path)
        cases = (
            ("U001 查询自己的扣费", "U001", list_charges, {}),
            ("U002 查询自己的退款", "U002", get_refund, {"refund_id": "R002"}),
            ("U001 尝试查询 U002 的退款", "U001", get_refund, {"refund_id": "R002"}),
            ("U001 查询自己的工单", "U001", get_ticket, {"ticket_id": "T001"}),
        )
        for title, actor_id, tool, arguments in cases:
            request = {
                "request_id": str(uuid.uuid4()), "session_id": "demo-" + actor_id,
                "actor_id": actor_id, "tool": tool.__name__, "arguments": arguments,
                "confirmation_id": None, "idempotency_key": None,
            }
            print("\n" + title)
            print(json.dumps(tool(request, db_path), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
