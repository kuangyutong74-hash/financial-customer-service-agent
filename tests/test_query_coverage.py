"""查询覆盖和混合诉求的通用回归，不依赖盲测编号。"""
import time
import unittest
import test_post_final_review as support
from test_service_decisions import DecisionClient


class PlannedClient(DecisionClient):
    def __init__(self, tasks, unsupported):
        super().__init__('out_of_scope', explicit=False)
        self.decision.update(query_tasks=tasks, unsupported_actions=unsupported)


class QueryCoverageTests(unittest.TestCase):
    setUp = support.PostFinalTests.setUp
    agent = support.PostFinalTests.agent
    def test_refund_relation_and_ticket_subject_are_rendered(self):
        agent = self.agent(DecisionClient('query', explicit=False))
        calls = [
            {'request': {'tool': 'get_refund'}, 'result': {'ok': True, 'data': {'refund_id': 'R-test', 'charge_id': 'C-test', 'status': 'processing'}}},
            {'request': {'tool': 'get_ticket'}, 'result': {'ok': True, 'data': {'ticket_id': 'T-test', 'summary': '核查导出失败', 'status': 'processing'}}},
        ]
        result = agent._finish(self.session, '占位', calls, set(), [], time.perf_counter())
        for fact in ['R-test', 'C-test', 'T-test', '核查导出失败']:
            self.assertIn(fact, result['reply'])

    def test_mixed_external_request_still_queries_charges(self):
        agent = self.agent(PlannedClient([{'tool': 'list_charges', 'record_id': ''}], ['external_business']))
        result = agent.respond(self.session, '先看本平台的扣费，再把外部贷款结清')
        self.assertIn('C001', result['reply'])
        self.assertIn('29', result['reply'])
        self.assertIn('无法办理', result['reply'])
        self.assertIn('结清', result['reply'])
        self.assertIsNone(result['ui_action'])
        self.assertTrue(any(c.get('request', {}).get('tool') == 'list_charges' for c in result['tool_calls']))

    def test_mixed_report_request_still_queries_quota(self):
        agent = self.agent(PlannedClient([{'tool': 'get_entitlements', 'record_id': ''}], ['generate_report']))
        result = agent.respond(self.session, '查当前详细报告余额，同时给我生成报告')
        self.assertIn('剩余', result['reply'])
        self.assertIn('无法实际生成报告', result['reply'])
        self.assertIsNone(result['ui_action'])
        self.assertTrue(any(c.get('request', {}).get('tool') == 'get_entitlements' for c in result['tool_calls']))

    def test_multiple_query_results_and_limitation_are_not_overwritten(self):
        agent = self.agent(PlannedClient([
            {'tool': 'get_membership', 'record_id': ''},
            {'tool': 'list_charges', 'record_id': ''},
            {'tool': 'get_entitlements', 'record_id': ''},
        ], ['financial_advice']))
        result = agent.respond(self.session, '看续费开关、扣费和报告额度，再推荐保险')
        for fact in ['自动续费', 'C001', '剩余', '保险']:
            self.assertIn(fact, result['reply'])

    def test_no_requested_identifier_means_no_guessed_record_lookup(self):
        agent = self.agent(PlannedClient([{'tool': 'get_refund', 'record_id': 'R-imagined'}], ['external_business']))
        result = agent.respond(self.session, '查我的退款，再办理贷款')
        self.assertFalse(any(c.get('request', {}).get('tool') == 'get_refund' for c in result['tool_calls']))
        self.assertIn('编号', result['reply'])

    def test_read_before_ineligible_refund_preserves_denial_reason(self):
        client = PlannedClient([{'tool': 'list_charges', 'record_id': ''}], [])
        client.decision.update(action='refund_eligibility', charge_id='C001')
        result = self.agent(client).respond(self.session, 'C001 是不是可以退？顺便查扣费')
        self.assertIn('C002', result['reply'])
        self.assertIn('同日最早', result['reply'])
        self.assertIn('人工核查', result['reply'])
