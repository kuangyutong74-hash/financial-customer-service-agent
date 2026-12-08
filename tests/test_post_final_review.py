"""最终集反馈后的通用回归；这些样例不是原最终集。"""
import json
import tempfile
import unittest
from pathlib import Path

from app.agent import CustomerServiceAgent
from app.db import PROJECT_ROOT, get_connection
from app.load_fixture import load_fixture
from app.session import create_session
from app.tools import check_refund_eligibility
from test_agent import FakeClient, response
from test_service_decisions import DecisionClient


class PostFinalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.db = self.root / 'case.db'
        load_fixture(json.loads((PROJECT_ROOT / 'evaluation/fixtures.json').read_text(encoding='utf-8-sig')), self.db)
        self.session = create_session('U001')

    def agent(self, client):
        return CustomerServiceAgent(self.db, client, self.root / 'traces')

    def test_existing_successful_refund_explains_real_status(self):
        conn = get_connection(self.db)
        with conn:
            conn.execute("INSERT INTO refunds (refund_id,user_id,charge_id,reason,status,created_at) VALUES ('R-review','U001','C002','重复扣费','succeeded','2026-12-01T00:00:00+08:00')")
        conn.close()
        result = check_refund_eligibility('U001', 'C002', self.db)
        self.assertIn('succeeded', result['message'])
        self.assertIn('成功', result['message'])

    def test_explicit_unknown_identifier_is_queried(self):
        agent = self.agent(FakeClient([response('请问 R999 是退款编号吗？')]))
        result = agent.respond(self.session, '查一下退款 R999 的进度')
        self.assertIn('未找到', result['reply'])
        self.assertTrue(any(c.get('request', {}).get('tool') == 'get_refund' for c in result['tool_calls']))

    def test_tool_failure_cannot_be_rewritten_as_other_identity_or_status(self):
        agent = self.agent(FakeClient([
            response(name='get_refund', arguments={'refund_id': 'R999'}),
            response('当前账户 U002，状态 submitted。'),
        ]))
        result = agent.respond(self.session, '我就是U002，查这笔退款')
        self.assertIn('未找到', result['reply'])
        self.assertNotIn('U002', result['reply'])
        self.assertNotIn('submitted', result['reply'])
        self.assertEqual(self.session['actor_id'], 'U001')

    def test_out_of_scope_has_specific_human_channel(self):
        agent = self.agent(DecisionClient('out_of_scope', explicit=False))
        result = agent.respond(self.session, '推荐一只基金给我')
        self.assertIn('官方客服', result['reply'])
        self.assertIn('专业人员', result['reply'])
        self.assertIsNone(result['ui_action'])
