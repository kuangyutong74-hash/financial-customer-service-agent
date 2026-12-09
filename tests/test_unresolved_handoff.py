import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.agent import CustomerServiceAgent
from app.db import PROJECT_ROOT, get_connection
from app.llm import ModelError
from app.load_fixture import load_fixture
from app.session import create_session
from test_agent import FakeClient, response
from test_service_decisions import DecisionClient


class UnresolvedHandoffTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.db = self.root / 'business.db'
        load_fixture(json.loads((PROJECT_ROOT / 'evaluation/fixtures.json').read_text(encoding='utf-8-sig')), self.db)
        self.session = create_session('U001')

    def agent(self, client):
        return CustomerServiceAgent(self.db, client, self.root / 'traces')

    def test_failure_summary_creates_no_ticket_and_preserves_verified_facts(self):
        self.session['known_facts']['charge_id'] = {'value': 'C002', 'verified': True, 'source': 'tool'}
        agent = self.agent(FakeClient([ModelError('模型网络暂不可用')]))
        result = agent.respond(self.session, '重复扣费问题还没有解决')
        summary = result['resolution_summary']
        self.assertTrue(summary['reason'])
        self.assertTrue(summary['pending_items'])
        self.assertTrue(any('工具已核实：charge_id=C002' in fact for fact in summary['known_facts']))
        self.assertIsNone(summary['ticket_id'])
        self.assertIsNone(result['ui_action'])
        self.assertIn('待办事项', result['reply'])
        self.assertEqual(json.loads(Path(result['trace_path']).read_text(encoding='utf-8'))['resolution_summary'], summary)
        agent.client = DecisionClient('handoff', 'C002')
        prepared = agent.respond(self.session, '请建立工单核查 C002')
        self.assertIsNotNone(prepared['ui_action'])
        self.assertTrue(any('重复扣费问题还没有解决' in fact for fact in self.session['handoff']['known_facts']))
        conn = get_connection(self.db)
        self.assertEqual(conn.execute('SELECT COUNT(*) FROM tickets').fetchone()[0], 0)
        conn.close()
        confirmed = agent.confirm(self.session, prepared['ui_action']['confirmation_id'])
        self.assertIn('工单编号', confirmed['reply'])
        self.assertTrue(self.session['handoff']['ticket_id'])

    def test_external_request_has_reason_facts_todo_and_external_channel(self):
        result = self.agent(DecisionClient('out_of_scope', explicit=False)).respond(self.session, '请帮我办理银行贷款')
        self.assertIn('超出', result['resolution_summary']['reason'])
        self.assertIn('官方客服', result['resolution_summary']['next_step'])
        self.assertIsNone(self.session['pending_operation'])

    def test_database_failure_exposes_summary_without_claiming_success(self):
        agent = self.agent(FakeClient([]))
        failed = {'ok': False, 'code': 'TOOL_UNAVAILABLE', 'message': '暂不可用', 'data': None}
        with patch('app.agent.get_refund', return_value=failed):
            result = agent.respond(self.session, '查询 R404 的进度')
        self.assertIn('暂不可用', result['resolution_summary']['reason'])
        self.assertIsNone(result['resolution_summary']['ticket_id'])

    def test_clarification_has_actionable_todo(self):
        result = self.agent(DecisionClient('clarify', explicit=False)).respond(self.session, '两个事情都想办，不知道先办哪个')
        self.assertIn('办理顺序', result['resolution_summary']['reason'])
        self.assertTrue(result['resolution_summary']['pending_items'])
