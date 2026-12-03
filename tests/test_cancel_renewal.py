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
from app.session import (
    cancel_pending, confirm_cancel_renewal, create_session, prepare_cancel_renewal,
)
from app.tools import cancel_auto_renew, get_membership


class CancelRenewalTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.db = Path(self.directory.name) / "test.db"
        fixture = json.loads(
            (PROJECT_ROOT / "evaluation" / "fixtures.json").read_text(encoding="utf-8-sig")
        )
        load_fixture(fixture, self.db)
        self.session = create_session("U001")
        membership = get_membership({"request_id": "query", "actor_id": "U001"}, self.db)
        prepare_cancel_renewal(self.session, membership["data"], self.db)
        self.pending = copy.deepcopy(self.session["pending_operation"])
        self.request = {
            "request_id": str(uuid.uuid4()), "session_id": self.session["session_id"],
            "actor_id": "U001", "tool": "cancel_auto_renew",
            "arguments": self.pending["arguments"],
            "confirmation_id": self.pending["confirmation_id"],
            "idempotency_key": self.pending["idempotency_key"],
        }

    def fetch(self, sql):
        connection = get_connection(self.db)
        try:
            return connection.execute(sql).fetchall()
        finally:
            connection.close()

    def execute(self, sql):
        connection = get_connection(self.db)
        try:
            with connection:
                connection.execute(sql)
        finally:
            connection.close()

    def assert_unchanged(self):
        self.assertEqual(self.fetch("SELECT SUM(auto_renew) FROM memberships")[0][0], 2)
        self.assertEqual(self.fetch("SELECT COUNT(*) FROM audit_events")[0][0], 0)
        self.assertEqual(self.fetch("SELECT COUNT(*) FROM operation_results")[0][0], 0)

    def test_success_and_replay(self):
        result = confirm_cancel_renewal(self.session, self.pending["confirmation_id"], self.db)
        self.assertTrue(result["ok"])
        self.assertIsNone(self.session["pending_operation"])
        replay = cancel_auto_renew(self.request, self.db)
        self.assertEqual(result, replay)
        states = self.fetch("SELECT auto_renew FROM memberships ORDER BY membership_id")
        self.assertEqual([row[0] for row in states], [0, 1])
        self.assertEqual(self.fetch("SELECT COUNT(*) FROM audit_events")[0][0], 1)
        self.assertEqual(self.fetch("SELECT status FROM confirmations")[0][0], "succeeded")
        self.assertEqual(self.fetch("SELECT COUNT(*) FROM refunds")[0][0], 1)
        self.assertEqual(self.fetch("SELECT COUNT(*) FROM tickets")[0][0], 0)

    def test_missing_confirmation(self):
        self.request["confirmation_id"] = None
        self.assertEqual(cancel_auto_renew(self.request, self.db)["code"], "CONFIRMATION_REQUIRED")
        self.assert_unchanged()

    def test_wrong_user_session_or_arguments(self):
        for field, value in (("actor_id", "U002"), ("session_id", "other"),
                             ("arguments", {"membership_id": "M002"})):
            request = copy.deepcopy(self.request)
            request[field] = value
            self.assertEqual(cancel_auto_renew(request, self.db)["code"], "CONFIRMATION_MISMATCH")
        self.assert_unchanged()

    def test_cancelled_confirmation(self):
        cancel_pending(self.session, self.db)
        self.assertEqual(cancel_auto_renew(self.request, self.db)["code"], "STATE_CONFLICT")
        self.assert_unchanged()

    def test_expired_confirmation(self):
        later = datetime.fromisoformat(self.pending["expires_at"]) + timedelta(seconds=1)
        self.assertEqual(
            cancel_auto_renew(self.request, self.db, later)["code"], "CONFIRMATION_EXPIRED"
        )
        self.assertEqual(self.fetch("SELECT status FROM confirmations")[0][0], "expired")
        self.assert_unchanged()

    def test_changed_state(self):
        self.execute("UPDATE memberships SET auto_renew = 0 WHERE membership_id = 'M001'")
        self.assertEqual(cancel_auto_renew(self.request, self.db)["code"], "STATE_CONFLICT")
        self.assertEqual(self.fetch("SELECT COUNT(*) FROM audit_events")[0][0], 0)

    def test_key_cannot_be_reused_for_different_operation(self):
        self.assertTrue(cancel_auto_renew(self.request, self.db)["ok"])
        changed = copy.deepcopy(self.request)
        changed["arguments"] = {"membership_id": "M002"}
        self.assertEqual(cancel_auto_renew(changed, self.db)["code"], "IDEMPOTENCY_CONFLICT")
        self.assertEqual(self.fetch("SELECT COUNT(*) FROM audit_events")[0][0], 1)

    def test_replay_after_expiry(self):
        result = cancel_auto_renew(self.request, self.db)
        later = datetime.fromisoformat(self.pending["expires_at"]) + timedelta(days=1)
        self.assertEqual(cancel_auto_renew(self.request, self.db, later), result)

    def test_transaction_rolls_back_if_audit_fails(self):
        self.execute("""
            CREATE TRIGGER fail_audit BEFORE INSERT ON audit_events
            BEGIN SELECT RAISE(ABORT, 'test failure'); END
        """)
        with self.assertRaises(sqlite3.IntegrityError):
            cancel_auto_renew(self.request, self.db)
        self.assert_unchanged()
        self.assertEqual(
            self.fetch("SELECT status FROM confirmations")[0][0], "awaiting_confirmation"
        )

    def test_simultaneous_retries_only_write_once(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: cancel_auto_renew(self.request, self.db), range(2)))
        self.assertTrue(results[0]["ok"])
        self.assertEqual(results[0], results[1])
        self.assertEqual(self.fetch("SELECT COUNT(*) FROM audit_events")[0][0], 1)

    def test_replaced_confirmation_is_invalid(self):
        membership = get_membership({"request_id": "q", "actor_id": "U001"}, self.db)
        prepare_cancel_renewal(self.session, membership["data"], self.db)
        self.assertEqual(cancel_auto_renew(self.request, self.db)["code"], "STATE_CONFLICT")
        self.assert_unchanged()


if __name__ == "__main__":
    unittest.main()
