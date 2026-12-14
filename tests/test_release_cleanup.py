"""收尾问题：跨类型去重、咨询边界、故障恢复与重复澄清。"""
import unittest
import test_post_final_review as support
from test_query_coverage import PlannedClient
from app.handoff import unresolved_summary


class ReleaseCleanupTests(unittest.TestCase):
    setUp = support.PostFinalTests.setUp
    agent = support.PostFinalTests.agent

    def test_record_prefix_corrects_wrong_tool_and_deduplicates(self):
        client = PlannedClient([{'tool': 'get_refund', 'record_id': 'T991'}, {'tool': 'get_ticket', 'record_id': 'T991'}], [])
        result = self.agent(client).respond(self.session, '查工单 T991 的进度')
        record_calls = [c for c in result['tool_calls'] if c.get('request', {}).get('tool') in ('get_ticket', 'get_refund')]
        self.assertEqual(len(record_calls), 1)
        self.assertEqual(record_calls[0]['request']['tool'], 'get_ticket')
        self.assertNotIn('退款申请', result['reply'])

    def test_catalog_consultation_drops_misclassified_data_limit(self):
        client = PlannedClient([{'tool': 'list_plans', 'record_id': ''}], ['monthly_summary_data'])
        result = self.agent(client).respond(self.session, '我只看每个月的收支总数，需要买付费档吗？顺便比较三档。')
        self.assertIn('基础版就够用', result['reply'])
        self.assertNotIn('没有个人记账流水', result['reply'])

    def test_actual_data_request_keeps_limit_even_with_plan_comparison(self):
        client = PlannedClient([{'tool': 'list_plans', 'record_id': ''}], ['monthly_summary_data'])
        result = self.agent(client).respond(self.session, '比较三种套餐，再查本月收支汇总，收入和支出合计是多少？')
        self.assertIn('没有个人记账流水', result['reply'])

    def test_successful_policy_retry_clears_unavailable_summary(self):
        calls = [
            {'request': {'tool': 'search_policy', 'arguments': {'query': '取消续费'}}, 'result': {'ok': False, 'code': 'TOOL_UNAVAILABLE', 'message': '暂不可用'}},
            {'request': {'tool': 'search_policy', 'arguments': {'query': 'MEM-01'}}, 'result': {'ok': True, 'code': 'OK', 'data': {'items': [{'policy_id': 'MEM-01'}]}}},
        ]
        self.assertIsNone(unresolved_summary(self.session, calls))

    def test_different_record_success_does_not_hide_first_failure(self):
        calls = [
            {'request': {'tool': 'get_ticket', 'arguments': {'ticket_id': 'T991'}}, 'result': {'ok': False, 'code': 'TOOL_UNAVAILABLE'}},
            {'request': {'tool': 'get_ticket', 'arguments': {'ticket_id': 'T992'}}, 'result': {'ok': True, 'code': 'OK', 'data': {'ticket_id': 'T992'}}},
        ]
        self.assertIsNotNone(unresolved_summary(self.session, calls))

    def test_missing_identifier_clarification_is_not_duplicated(self):
        client = PlannedClient([{'tool': 'get_ticket', 'record_id': ''}], [])
        result = self.agent(client).respond(self.session, '我的工单查到哪了？')
        self.assertEqual(result['reply'].count('当前账户共有 0 个人工工单'), 1)
        self.assertTrue(any(c['request']['tool']=='list_tickets' for c in result['tool_calls']))



    def test_charge_question_does_not_replay_old_ticket_or_treat_charge_as_refund_id(self):
        client = PlannedClient([
            {'tool': 'get_ticket', 'record_id': 'T991'},
            {'tool': 'get_refund', 'record_id': 'C002'},
        ], [])
        result = self.agent(client).respond(self.session, '核对一下 C002 扣了多少钱，这笔钱已经退了吗？')
        self.assertIn('C002 扣了 29 元', result['reply'])
        self.assertNotIn('C001', result['reply'])
        tools = [call['request']['tool'] for call in result['tool_calls'] if 'request' in call]
        self.assertIn('list_charges', tools)
        self.assertNotIn('get_ticket', tools)
        self.assertNotIn('get_refund', tools)

    def test_basic_feature_question_recovers_from_data_misclassification(self):
        client = PlannedClient([], ['monthly_summary_data'])
        result = self.agent(client).respond(self.session, '基础版能看每月收支汇总吗？会不会占详细报告次数？')
        self.assertIn('不占用详细分析报告次数', result['reply'])
        self.assertNotIn('套餐比较', result['reply'])
        self.assertNotIn('没有个人记账流水', result['reply'])
