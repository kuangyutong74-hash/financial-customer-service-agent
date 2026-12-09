"""留出反馈后的通用机制测试，不读取留出题目。"""
import unittest
import test_post_final_review as support
from test_agent import FakeClient, response
from test_service_decisions import DecisionClient
from test_query_coverage import PlannedClient


class FollowupSemanticsTests(unittest.TestCase):
    setUp = support.PostFinalTests.setUp
    agent = support.PostFinalTests.agent

    def test_catalog_explains_free_summary_without_quota(self):
        client = PlannedClient([{'tool': 'list_plans', 'record_id': ''}], [])
        result = self.agent(client).respond(self.session, '只看每月收支汇总，哪种套餐就够了？')
        self.assertIn('基础版就够用', result['reply'])
        self.assertIn('月度收支汇总不占用详细分析报告额度', result['reply'])

    def test_explicit_ticket_query_cannot_be_lost_in_classifier(self):
        for message in ['工单 T991 现在处理到哪了？', 'T991 这个单号不存在了吗？']:
            with self.subTest(message=message):
                agent = self.agent(DecisionClient('query', explicit=False))
                result = agent.respond(self.session, message)
                calls = [c for c in result['tool_calls'] if c.get('request', {}).get('tool') == 'get_ticket']
                self.assertEqual(len(calls), 1)
                self.assertEqual(calls[0]['request']['arguments']['ticket_id'], 'T991')
                self.assertEqual(calls[0]['result']['code'], 'NOT_FOUND')
                self.assertIn('未找到', result['reply'])

    def test_negated_ticket_query_does_not_trigger_fallback(self):
        result = self.agent(DecisionClient('consult', explicit=False)).respond(self.session, '不要查 T991，只说明工单的用途')
        self.assertFalse(any(c.get('request', {}).get('tool') == 'get_ticket' for c in result['tool_calls']))

    def test_monthly_summary_cannot_be_replaced_by_membership_charges(self):
        client = PlannedClient([{'tool': 'list_charges', 'record_id': ''}], [])
        result = self.agent(client).respond(self.session, '帮我看看本月收支汇总，收入和支出合计是多少？')
        self.assertFalse(any(c.get('request', {}).get('tool') == 'list_charges' for c in result['tool_calls']))
        self.assertIn('没有个人记账流水', result['reply'])
        self.assertIn('不能用会员扣费', result['reply'])
        self.assertNotIn('C001', result['reply'])

    def test_summary_and_membership_charges_remain_two_distinct_requests(self):
        client = PlannedClient([{'tool': 'list_charges', 'record_id': ''}], [])
        result = self.agent(client).respond(self.session, '会员扣费请查一下，另查本月收支汇总')
        self.assertTrue(any(c.get('request', {}).get('tool') == 'list_charges' for c in result['tool_calls']))
        self.assertIn('C001', result['reply'])
        self.assertIn('没有个人记账流水', result['reply'])

    def test_generated_hyphenated_identifier_is_queried(self):
        result = self.agent(DecisionClient('query', explicit=False)).respond(self.session, '工单 T-1234-abcd 有没有结果？')
        self.assertTrue(any(c.get('request', {}).get('arguments') == {'ticket_id': 'T-1234-abcd'} for c in result['tool_calls']))

    def test_free_reply_cannot_claim_missing_without_query(self):
        result = self.agent(FakeClient([response('该工单不存在，请重新申请。')])).respond(self.session, '帮我看看之前那个工单')
        self.assertIn('尚未完成', result['reply'])
        self.assertNotIn('该工单不存在', result['reply'])

    def test_free_tool_call_cannot_treat_fees_as_personal_expenses(self):
        client = FakeClient([response(name='list_charges'), response('本月个人总支出为58元。')])
        result = self.agent(client).respond(self.session, '查询本月收支汇总，收入和支出合计是多少')
        self.assertIn('没有个人记账流水', result['reply'])
        self.assertNotIn('总支出为58元', result['reply'])
        call = next(c for c in result['tool_calls'] if c.get('request', {}).get('tool') == 'list_charges')
        self.assertEqual(call['result']['code'], 'UNSUPPORTED_DATA_SOURCE')
