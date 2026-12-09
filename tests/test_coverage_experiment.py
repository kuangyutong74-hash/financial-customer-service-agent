"""开发实验：故意遗漏规划或回复，验证查询覆盖及否定边界。"""
import unittest
import test_post_final_review as support
from test_agent import FakeClient, response
from test_service_decisions import DecisionClient


class CoverageExperimentTests(unittest.TestCase):
    setUp = support.PostFinalTests.setUp
    agent = support.PostFinalTests.agent

    def test_missing_plan_still_queries_two_explicit_requests(self):
        result = self.agent(DecisionClient('query', explicit=False)).respond(
            self.session, '请查会员扣费记录；再查自动续费状态')
        names = {c['request']['tool'] for c in result['tool_calls']}
        self.assertTrue({'list_charges', 'get_membership'} <= names)
        self.assertIn('C001', result['reply'])
        self.assertIn('自动续费', result['reply'])

    def test_quota_query_is_preserved_beside_ticket(self):
        result = self.agent(DecisionClient('query', explicit=False)).respond(
            self.session, '查工单 T999；再查详细报告剩余额度')
        self.assertTrue(any(c['request']['tool'] == 'get_entitlements' for c in result['tool_calls']))
        self.assertIn('剩余', result['reply'])

    def test_free_tool_results_cannot_be_dropped(self):
        result = self.agent(FakeClient([response(name='list_charges'), response('已查看。')])).respond(
            self.session, '帮我看看账户记录')
        self.assertIn('C001', result['reply'])

    def test_coverage_reports_not_found_separately(self):
        result = self.agent(DecisionClient('query', explicit=False)).respond(self.session, '查 T999')
        self.assertEqual(result['query_coverage'][0]['status'], 'not_found')

    def test_negation_and_consultation_do_not_add_account_queries(self):
        for text in ['不要查会员扣费记录，只介绍用途', '如果查自动续费状态会收费吗？', '先别查详细报告额度']:
            with self.subTest(text=text):
                result = self.agent(DecisionClient('consult', explicit=False)).respond(self.session, text)
                self.assertEqual(result['tool_calls'], [])

    def test_query_does_not_prepare_write(self):
        result = self.agent(DecisionClient('query', explicit=False)).respond(
            self.session, '先别取消续费；只查自动续费状态')
        self.assertIsNone(result['ui_action'])
        self.assertIsNone(self.session['pending_operation'])
        self.assertTrue(any(c['request']['tool'] == 'get_membership' for c in result['tool_calls']))
