"""相同processing状态必须按记录类型解释。"""
import time
import tempfile
import unittest
from pathlib import Path

from app.agent import CustomerServiceAgent
from app.session import create_session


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
