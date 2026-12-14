"""相同processing状态必须按记录类型解释。"""
import time
import tempfile
import unittest
from pathlib import Path

from app.agent import CustomerServiceAgent
from app.session import create_session
from app.service_replies import query_reply, confirmation_reply


class RecordStatusTests(unittest.TestCase):
    def test_ticket_processing_and_refund_processing_are_distinct(self):
        with tempfile.TemporaryDirectory() as directory:
            agent = CustomerServiceAgent(Path(directory) / 'unused.db', client=object(), trace_dir=Path(directory) / 'traces')
            for tool, field, identifier in [('get_ticket', 'ticket_id', 'T-review'), ('get_refund', 'refund_id', 'R-review')]:
                with self.subTest(tool=tool):
                    call = {'request': {'tool': tool}, 'result': {'ok': True, 'data': {field: identifier, 'status': 'processing'}}}
                    result = agent._finish(create_session('U001'), '模型占位回复', [call], set(), [], time.perf_counter())
                    self.assertNotIn('processing', result['reply'])
                    self.assertEqual('processing', call['result']['data']['status'])
                    self.assertIn('处理中', result['reply'])
                    if tool == 'get_ticket':
                        self.assertIn('工单', result['reply'])
                        self.assertNotIn('到账', result['reply'])
                        self.assertNotIn('退款', result['reply'])
                    else:
                        self.assertIn('尚未确认到账', result['reply'])

    def test_ticket_receipt_and_progress_omit_unrequested_details(self):
        data = {'ticket_id': 'T123', 'status': 'open', 'summary': '核查会员扣费', 'created_at': '2026-12-14T10:30:00+08:00'}
        result = {'ok': True, 'data': data, 'message': '内部执行详情'}
        call = {'request': {'tool': 'get_ticket'}, 'result': result}
        self.assertEqual(confirmation_reply(result), '已创建人工核查工单，目前等待处理。\n\n工单编号：T123。')
        progress = query_reply(call, '查 T123 的进度')
        self.assertIn('等待处理', progress)
        self.assertNotIn('核查会员扣费', progress)
        self.assertNotIn('2026', progress)
        details = query_reply(call, '查 T123 的核查主题和提交时间')
        self.assertIn('核查会员扣费', details)
        self.assertIn('2026年12月14日 10:30', details)
