import copy
import json
import sqlite3
import tempfile
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

from app.db import PROJECT_ROOT, get_connection
from app.load_fixture import load_fixture
from app.session import create_session, prepare_refund, confirm_operation, cancel_pending
from app.tools import submit_refund


class RefundTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = Path(self.temp.name) / "refund.db"
        fixture = json.loads((PROJECT_ROOT / "evaluation" / "fixtures.json").read_text(encoding="utf-8-sig"))
        load_fixture(fixture, self.db)
        self.session = create_session("U001")

    def request(self, session=None):
        session = session or self.session
        response = prepare_refund(session, "C002", "重复扣费", self.db)
        self.assertIsNotNone(response["ui_action"])
        pending = session["pending_operation"]
        return {
            "request_id": str(uuid.uuid4()), "actor_id": session["actor_id"],
            "session_id": session["session_id"], "tool": "submit_refund",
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

    def test_success_replay_and_no_payment(self):
        request = self.request()
        result = confirm_operation(self.session, request["confirmation_id"], self.db)
        self.assertTrue(result["ok"])
        self.assertEqual(result["data"]["status"], "submitted")
        self.assertEqual(submit_refund(request, self.db), result)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM refunds")[0][0], 2)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM audit_events")[0][0], 1)
        self.assertEqual(self.sql("SELECT status FROM charges WHERE charge_id='C002'")[0][0], "paid")
        self.assertEqual(self.session["known_facts"]["refund_id"]["value"], result["data"]["refund_id"])

    def test_first_charge_is_ineligible(self):
        response = prepare_refund(self.session, "C001", "重复扣费", self.db)
        self.assertEqual(response["code"], "BUSINESS_RULE_VIOLATION")
        self.assertIsNone(self.session["pending_operation"])

    def test_foreign_charge(self):
        self.assertEqual(prepare_refund(self.session, "C003", "重复扣费", self.db)["code"], "NOT_FOUND")

    def test_existing_processing_request(self):
        response = prepare_refund(create_session("U002"), "C003", "重复扣费", self.db)
        self.assertEqual(response["code"], "ALREADY_EXISTS")

    def test_rejected_request_allows_retry(self):
        self.sql("UPDATE refunds SET status='rejected' WHERE refund_id='R002'")
        response = prepare_refund(create_session("U002"), "C003", "重复扣费", self.db)
        self.assertIsNotNone(response["ui_action"])

    def test_new_request_after_success_is_blocked(self):
        request = self.request()
        self.assertTrue(submit_refund(request, self.db)["ok"])
        self.assertEqual(prepare_refund(self.session, "C002", "重复扣费", self.db)["code"], "ALREADY_EXISTS")

    def test_same_timestamp_uses_charge_id(self):
        self.sql("UPDATE charges SET charged_at='2026-12-01T10:00:00+08:00' WHERE user_id='U001'")
        self.assertEqual(prepare_refund(self.session, "C001", "重复扣费", self.db)["code"], "BUSINESS_RULE_VIOLATION")
        self.assertTrue(submit_refund(self.request(), self.db)["ok"])

    def test_different_days_are_not_duplicates(self):
        self.sql("UPDATE charges SET charged_at='2026-12-02T10:00:00+08:00' WHERE charge_id='C002'")
        self.assertEqual(prepare_refund(self.session, "C002", "重复扣费", self.db)["code"], "BUSINESS_RULE_VIOLATION")

    def test_missing_expired_cancelled_and_tampered_confirmations(self):
        request = self.request()
        missing = copy.deepcopy(request)
        missing["confirmation_id"] = None
        self.assertEqual(submit_refund(missing, self.db)["code"], "CONFIRMATION_REQUIRED")
        changed = copy.deepcopy(request)
        changed["arguments"]["reason"] = "新原因"
        self.assertEqual(submit_refund(changed, self.db)["code"], "CONFIRMATION_MISMATCH")
        later = datetime.fromisoformat(self.session["pending_operation"]["expires_at"]) + timedelta(seconds=1)
        self.assertEqual(submit_refund(request, self.db, later)["code"], "CONFIRMATION_EXPIRED")
        request = self.request()
        cancel_pending(self.session, self.db)
        self.assertEqual(submit_refund(request, self.db)["code"], "STATE_CONFLICT")
        self.assertEqual(self.sql("SELECT COUNT(*) FROM audit_events")[0][0], 0)

    def test_two_sessions_cannot_create_two_refunds(self):
        requests = [self.request(), self.request(create_session("U001"))]
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda request: submit_refund(request, self.db), requests))
        self.assertEqual(sorted(result["code"] for result in results), ["ALREADY_EXISTS", "OK"])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM refunds WHERE charge_id='C002'")[0][0], 1)

    def test_conditions_are_rechecked_after_confirmation(self):
        request = self.request()
        self.sql("UPDATE charges SET status='refunded' WHERE charge_id='C002'")
        self.assertEqual(submit_refund(request, self.db)["code"], "BUSINESS_RULE_VIOLATION")
        self.assertEqual(self.sql("SELECT COUNT(*) FROM audit_events")[0][0], 0)

    def test_audit_failure_rolls_back_insert(self):
        request = self.request()
        self.sql("""CREATE TRIGGER fail_refund_audit BEFORE INSERT ON audit_events
            BEGIN SELECT RAISE(ABORT, 'test failure'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            submit_refund(request, self.db)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM refunds")[0][0], 1)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM operation_results")[0][0], 0)
        self.assertEqual(self.sql("SELECT status FROM confirmations")[0][0], "awaiting_confirmation")


if __name__ == "__main__":
    unittest.main()
