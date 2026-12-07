import copy
import json
import sqlite3
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from app.db import PROJECT_ROOT, get_connection, initialize_database
from app.load_fixture import load_fixture
from app.membership import query_entitlements
from app.session import create_session, prepare_cancel_renewal, confirm_operation
from app.tools import get_entitlements, get_membership, list_plans, search_policy


class MembershipTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.db = self.root / "membership.db"
        self.fixture = json.loads((PROJECT_ROOT / "evaluation" / "membership_fixtures.json").read_text(encoding="utf-8-sig"))
        load_fixture(self.fixture, self.db)
        self.now = datetime.fromisoformat("2026-12-05T10:00:00+08:00")

    def test_standard_quota_exhausted(self):
        rights = query_entitlements("U001", self.db, self.now)
        self.assertEqual((rights["plan_id"], rights["fee_fen"], rights["report_quota"], rights["reports_used"], rights["reports_remaining"]),
                         ("standard", 2900, 3, 3, 0))

    def test_premium_quota_and_family_feature(self):
        rights = query_entitlements("U002", self.db, self.now)
        self.assertEqual((rights["report_quota"], rights["reports_used"], rights["reports_remaining"]), (10, 4, 6))
        self.assertIn("家庭账本", rights["features"])

    def test_basic_is_free_and_has_summary_not_detailed_reports(self):
        rights = query_entitlements("U003", self.db, self.now)
        self.assertEqual(rights["fee_fen"], 0)
        self.assertFalse(rights["auto_renew"])
        self.assertEqual(rights["report_quota"], 0)
        self.assertIn("月度收支汇总", rights["features"])
        self.assertNotIn("详细分析报告", rights["features"])

    def test_period_end_is_exclusive_and_not_automatic_renewal(self):
        right_before = query_entitlements("U002", self.db, datetime.fromisoformat("2026-12-31T23:59:59+08:00"))
        expired = query_entitlements("U002", self.db, datetime.fromisoformat("2027-01-01T00:00:00+08:00"))
        self.assertEqual(right_before["effective_plan_id"], "premium")
        self.assertEqual(expired["effective_plan_id"], "basic")
        self.assertFalse(expired["period_active"])
        self.assertEqual(expired["report_quota"], 0)
        self.assertEqual(expired["recorded_period_reports_used"], 4)

    def test_query_is_read_only_and_respects_current_identity(self):
        before = self.db.read_bytes()
        request = {"request_id": "q", "actor_id": "U001", "arguments": {}}
        result = get_entitlements(request, self.db, self.now)
        self.assertTrue(result["ok"])
        self.assertEqual(result["data"]["plan_id"], "standard")
        request["arguments"] = {"actor_id": "U002"}
        self.assertEqual(get_entitlements(request, self.db, self.now)["code"], "INVALID_ARGUMENT")
        self.assertEqual(self.db.read_bytes(), before)

    def test_cancel_does_not_reset_usage_or_remove_current_rights(self):
        request = {"request_id": "q", "actor_id": "U001"}
        membership = get_membership(request, self.db)["data"]
        session = create_session("U001")
        prepared = prepare_cancel_renewal(session, membership, self.db)
        result = confirm_operation(session, prepared["ui_action"]["confirmation_id"], self.db)
        self.assertTrue(result["ok"])
        rights = query_entitlements("U001", self.db, self.now)
        self.assertFalse(rights["auto_renew"])
        self.assertEqual(rights["effective_plan_id"], "standard")
        self.assertEqual(rights["reports_used"], 3)

    def test_old_fixture_is_still_supported(self):
        fixture = json.loads((PROJECT_ROOT / "evaluation" / "fixtures.json").read_text(encoding="utf-8-sig"))
        db = self.root / "old-fixture.db"
        load_fixture(fixture, db)
        self.assertEqual(query_entitlements("U001", db, self.now)["plan_id"], "standard")

    def test_invalid_membership_fixture_is_rolled_back(self):
        for field, value in (("reports_used", 4), ("plan_id", "premium"),
                             ("period_end", "2026-11-01T00:00:00+08:00")):
            fixture = copy.deepcopy(self.fixture)
            fixture["memberships"][0][field] = value
            with self.subTest(field=field):
                with self.assertRaises(ValueError):
                    load_fixture(fixture, self.root / (field + ".db"))

    def test_catalog_and_rule_sources_agree(self):
        catalog = list_plans({"request_id": "plans", "arguments": {}})["data"]["plans"]
        for plan in catalog:
            policy = search_policy({"request_id": "rules", "arguments": {"query": plan["policy_id"]}})
            item = next(item for item in policy["data"]["items"] if item["policy_id"] == plan["policy_id"])
            self.assertIn(str(plan["fee_fen"]), item["content"])
            self.assertIn(str(plan["report_quota"]), item["content"])

    def test_legacy_schema_migration_preserves_original_fields(self):
        db = self.root / "legacy.db"
        connection = sqlite3.connect(db)
        connection.executescript("""
            CREATE TABLE users(user_id TEXT PRIMARY KEY,display_name TEXT NOT NULL);
            CREATE TABLE memberships(membership_id TEXT PRIMARY KEY,user_id TEXT NOT NULL UNIQUE,
                auto_renew INTEGER NOT NULL,fee_fen INTEGER NOT NULL,updated_at TEXT NOT NULL);
            INSERT INTO users VALUES ('U001','历史模拟用户');
            INSERT INTO memberships VALUES ('M001','U001',0,2900,'2026-12-03T00:00:00+08:00');
        """)
        connection.close()
        initialize_database(db, seed=False)
        initialize_database(db, seed=False)
        rights = query_entitlements("U001", db, self.now)
        self.assertEqual(rights["plan_id"], "standard")
        self.assertFalse(rights["auto_renew"])
        connection = get_connection(db)
        try:
            self.assertEqual(connection.execute("SELECT updated_at FROM memberships").fetchone()[0], "2026-12-03T00:00:00+08:00")
        finally:
            connection.close()


if __name__ == "__main__":
    unittest.main()
