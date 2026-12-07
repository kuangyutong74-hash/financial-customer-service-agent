"""B 的两处开发集反馈：通用逻辑回归，不依赖模型输出。"""
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from app.db import PROJECT_ROOT
from app.load_fixture import load_fixture
from app.membership import query_entitlements
from app.service_replies import entitlement_reply
from app.tools import check_refund_eligibility


class ReviewRegressionTests(unittest.TestCase):
    def test_earliest_charge_has_specific_reason_and_manual_option(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / 'case.db'
            fixture = json.loads((PROJECT_ROOT / 'evaluation/fixtures.json').read_text(encoding='utf-8-sig'))
            load_fixture(fixture, db)
            result = check_refund_eligibility('U001', 'C001', db)
            self.assertEqual(result['code'], 'BUSINESS_RULE_VIOLATION')
            self.assertIn('同日最早', result['message'])
            self.assertIn('人工核查', result['message'])
            self.assertTrue(check_refund_eligibility('U001', 'C002', db)['ok'])

    def test_future_registration_is_distinct_from_historical_usage(self):
        fixture = json.loads((PROJECT_ROOT / 'evaluation/membership_fixtures.json').read_text(encoding='utf-8-sig'))
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / 'case.db'
            load_fixture(fixture, db)
            future = query_entitlements('U001', db, datetime.fromisoformat('2026-11-01T00:00:00+08:00'))
            reply = entitlement_reply(future)
            self.assertIn('未来周期', reply)
            self.assertIn('预置', reply)
            self.assertNotIn('历史已用', reply)
            self.assertEqual(future['reports_used'], 0)
            past = query_entitlements('U001', db, datetime.fromisoformat('2027-02-01T00:00:00+08:00'))
            self.assertIn('历史已用 3 次', entitlement_reply(past))
