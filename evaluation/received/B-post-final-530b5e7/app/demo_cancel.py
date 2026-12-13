"""用临时数据库演示取消续费，不修改 service.db 或 integration.db。"""

import json
import tempfile
import uuid
from pathlib import Path

from app.db import PROJECT_ROOT, get_connection
from app.load_fixture import load_fixture
from app.session import create_session, prepare_cancel_renewal, confirm_cancel_renewal
from app.tools import get_membership


def main():
    fixture = json.loads(
        (PROJECT_ROOT / "evaluation" / "fixtures.json").read_text(encoding="utf-8-sig")
    )
    with tempfile.TemporaryDirectory() as directory:
        db_path = Path(directory) / "demo.db"
        load_fixture(fixture, db_path)
        session = create_session("U001")
        request = {
            "request_id": str(uuid.uuid4()), "actor_id": session["actor_id"],
            "session_id": session["session_id"], "tool": "get_membership",
            "arguments": {}, "confirmation_id": None, "idempotency_key": None,
        }
        before = get_membership(request, db_path)
        print("1. 办理前：", before["data"])
        response = prepare_cancel_renewal(session, before["data"], db_path)
        print("2. 待确认：", response["ui_action"]["summary"])
        confirmation_id = response["ui_action"]["confirmation_id"]
        # 模拟用户点击确认；实际网页接入时，只在按钮事件中调用。
        result = confirm_cancel_renewal(session, confirmation_id, db_path)
        print("3. 模拟确认结果：", json.dumps(result, ensure_ascii=False))
        replay = confirm_cancel_renewal(session, confirmation_id, db_path)
        print("4. 重复确认沿用原事件：", result["event_id"] == replay["event_id"])
        print("5. 办理后：", get_membership(request, db_path)["data"])
        connection = get_connection(db_path)
        try:
            count = connection.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0]
            print("6. 成功操作事件数：", count)
            other = connection.execute(
                "SELECT auto_renew FROM memberships WHERE membership_id = 'M002'"
            ).fetchone()[0]
            print("7. U002 的续费仍开启：", bool(other))
        finally:
            connection.close()


if __name__ == "__main__":
    main()
