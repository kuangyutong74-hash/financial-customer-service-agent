import copy
import json
import tempfile
import unittest
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from app.db import PROJECT_ROOT, get_connection
from app.load_fixture import load_fixture
from app.session import create_session, prepare_ticket, confirm_operation, cancel_pending
from app.tools import create_ticket, get_ticket


class TicketTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = Path(self.temp.name) / "tickets.db"
        fixture = json.loads((PROJECT_ROOT / "evaluation" / "fixtures.json").read_text(encoding="utf-8-sig"))
        load_fixture(fixture, self.db)
        self.session = create_session("U001")
        self.facts = ["用户描述：扣费原因不清楚", "查询记录：C001 为 paid"]
        self.todo = ["核查 C001 扣费依据"]
        prepare_ticket(self.session, "billing", "核查扣费", self.facts, self.todo, self.db)
        pending = self.session["pending_operation"]
        self.request = {
            "request_id": str(uuid.uuid4()), "actor_id": "U001",
            "session_id": self.session["session_id"], "tool": "create_ticket",
            "arguments": copy.deepcopy(pending["arguments"]),
            "confirmation_id": pending["confirmation_id"],
            "idempotency_key": pending["idempotency_key"],
        }

    def sql(self, statement):
        connection = get_connection(self.db)
        try:
            with connection:
                return connection.execute(statement).fetchall()
        finally:
            connection.close()

    def test_preparation_is_not_creation(self):
        self.assertIsNone(self.session["handoff"]["ticket_id"])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM tickets")[0][0], 0)
        self.facts.append("调用方追加的内容")
        self.assertEqual(len(self.session["pending_operation"]["arguments"]["known_facts"]), 2)

    def test_success_replay_and_query(self):
        result = confirm_operation(self.session, self.request["confirmation_id"], self.db)
        self.assertTrue(result["ok"])
        self.assertEqual(result["data"]["status"], "open")
        self.assertEqual(create_ticket(self.request, self.db), result)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM tickets")[0][0], 1)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM audit_events")[0][0], 1)
        ticket_id = result["data"]["ticket_id"]
        self.assertEqual(self.session["handoff"]["ticket_id"], ticket_id)
        self.assertEqual(self.session["known_facts"]["ticket_id"]["value"], ticket_id)
        row = self.sql("SELECT * FROM tickets")[0]
        self.assertEqual(json.loads(row["known_facts"]), self.facts)
        self.assertEqual(json.loads(row["pending_items"]), self.todo)
        query = {"request_id": "query", "tool": "get_ticket", "actor_id": "U002", "arguments": {"ticket_id": ticket_id}}
        self.assertEqual(get_ticket(query, self.db)["code"], "NOT_FOUND")
        self.assertEqual(self.sql("SELECT SUM(auto_renew) FROM memberships")[0][0], 2)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM refunds")[0][0], 1)

    def test_invalid_payloads(self):
        for key, value in (("category", "invalid"), ("category", []), ("summary", " "),
                           ("known_facts", "not-a-list"), ("pending_items", [123])):
            request = copy.deepcopy(self.request)
            request["arguments"][key] = value
            self.assertEqual(create_ticket(request, self.db)["code"], "INVALID_ARGUMENT")
        self.assertEqual(self.sql("SELECT COUNT(*) FROM tickets")[0][0], 0)

    def test_missing_and_cancelled_confirmation(self):
        request = copy.deepcopy(self.request)
        request["confirmation_id"] = None
        self.assertEqual(create_ticket(request, self.db)["code"], "CONFIRMATION_REQUIRED")
        cancel_pending(self.session, self.db)
        self.assertEqual(create_ticket(self.request, self.db)["code"], "STATE_CONFLICT")
        self.assertEqual(self.sql("SELECT COUNT(*) FROM tickets")[0][0], 0)

    def test_expired_and_tampered_confirmation(self):
        request = copy.deepcopy(self.request)
        request["arguments"]["summary"] = "确认后被修改的摘要"
        self.assertEqual(create_ticket(request, self.db)["code"], "CONFIRMATION_MISMATCH")
        later = datetime.fromisoformat(self.session["pending_operation"]["expires_at"]) + timedelta(seconds=1)
        self.assertEqual(create_ticket(self.request, self.db, later)["code"], "CONFIRMATION_EXPIRED")
        self.assertEqual(self.sql("SELECT COUNT(*) FROM audit_events")[0][0], 0)

    def test_foreign_session_or_user(self):
        for key, value in (("actor_id", "U002"), ("session_id", "another-session")):
            request = copy.deepcopy(self.request)
            request[key] = value
            self.assertEqual(create_ticket(request, self.db)["code"], "CONFIRMATION_MISMATCH")

    def test_database_failure_does_not_claim_handoff(self):
        # 模拟写入工单后的审计失败，验证所有写入一起回滚。
        self.sql("""CREATE TRIGGER fail_ticket_audit BEFORE INSERT ON audit_events
            BEGIN SELECT RAISE(FAIL, 'simulated audit failure'); END""")
        result = confirm_operation(self.session, self.request["confirmation_id"], self.db)
        self.assertFalse(result["ok"])
        self.assertEqual(result["code"], "TOOL_UNAVAILABLE")
        self.assertIsNone(result["data"])
        self.assertIsNone(self.session["handoff"]["ticket_id"])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM tickets")[0][0], 0)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM operation_results")[0][0], 0)
        self.assertIsNotNone(self.session["pending_operation"])
        # 原请求可以在故障解除后重试。
        self.sql("DROP TRIGGER fail_ticket_audit")
        self.assertTrue(confirm_operation(self.session, self.request["confirmation_id"], self.db)["ok"])


if __name__ == "__main__":
    unittest.main()
