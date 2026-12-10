"""查询事实不能覆盖具体澄清和已检索规则，也不能放回未经核实的账户结论。"""
import unittest
from unittest.mock import patch
import test_post_final_review as support
from test_agent import FakeClient, response
from test_query_coverage import PlannedClient
from test_service_decisions import DecisionClient


class ReplyCompositionTests(unittest.TestCase):
    setUp = support.PostFinalTests.setUp
    agent = support.PostFinalTests.agent

    def test_specific_refund_question_survives_charge_rendering(self):
        result = self.agent(FakeClient([response(name='list_charges'), response('请问要退哪一笔扣费？退款原因是什么？')])).respond(self.session, '我想退款')
        self.assertIn('C001', result['reply'])
        self.assertIn('要退哪一笔扣费', result['reply'])
        self.assertIn('退款原因是什么', result['reply'])

    def test_ambiguous_cancellation_question_survives_membership_rendering(self):
        result = self.agent(FakeClient([response(name='get_membership'), response('您要取消哪项服务？')])).respond(self.session, '先查会员状态，再确认取消目标')
        self.assertIn('自动续费开启', result['reply'])
        self.assertIn('取消哪项服务', result['reply'])

    def test_imperative_information_request_survives(self):
        result=self.agent(FakeClient([response(name='list_charges'),response('请提供要退的扣费编号及退款原因。')])).respond(self.session,'我想退款')
        self.assertIn('请提供要退的扣费编号及退款原因',result['reply'])

    def test_raw_account_assertion_is_still_replaced(self):
        result = self.agent(FakeClient([response(name='get_membership'), response('您的自动续费已经关闭。您要查询哪项服务？')])).respond(self.session, '查账户')
        self.assertIn('自动续费开启', result['reply'])
        self.assertNotIn('已经关闭', result['reply'])
        self.assertIn('查询哪项服务', result['reply'])

    def test_policy_answer_survives_account_query(self):
        client=FakeClient([response(name='search_policy',arguments={'query':'MEM-01'}),response(name='get_membership'),response('取消续费不退还既有扣费。[MEM-01]')])
        result=self.agent(client).respond(self.session, '取消续费会退钱吗？')
        self.assertIn('不退还既有扣费',result['reply'])
        self.assertIn('[MEM-01]',result['reply'])

    def test_query_plan_does_not_skip_requested_policy_explanation(self):
        client=PlannedClient([{'tool':'list_charges','record_id':''}],[])
        result=self.agent(client).respond(self.session,'查会员扣费，并解释取消续费是否影响当期权益')
        self.assertIn('C001',result['reply'])
        self.assertIn('不立即终止当期权益',result['reply'])
        self.assertTrue(any(c['request']['tool']=='search_policy' for c in result['tool_calls']))

    def test_missing_policy_is_not_replaced_by_hardcoded_answer(self):
        client=PlannedClient([{'tool':'get_membership','record_id':''}],[])
        failure={'ok':False,'code':'TOOL_UNAVAILABLE','message':'本轮规则查询失败','data':None}
        with patch('app.agent.search_policy',return_value=failure):
            result=self.agent(client).respond(self.session,'停止续费会立即收回当期权益吗？')
        self.assertIn('规则查询失败',result['reply'])
        self.assertNotIn('不立即终止当期权益',result['reply'])

    def test_pure_account_query_does_not_gain_unrequested_policy_call(self):
        result=self.agent(PlannedClient([{'tool':'get_membership','record_id':''}],[])).respond(self.session,'只查自动续费状态')
        self.assertFalse(any(c['request']['tool']=='search_policy' for c in result['tool_calls']))

    def test_vague_cancellation_cannot_prepare_renewal_card(self):
        result=self.agent(DecisionClient('cancel_renewal')).respond(self.session,'给我取消那个服务')
        self.assertIsNone(result['ui_action'])
        self.assertIn('哪项服务',result['reply'])

    def test_explicit_refund_target_is_not_lost_in_clarify_plan(self):
        client=DecisionClient('clarify',reason='重复扣费')
        result=self.agent(client).respond(self.session,'请为C002申请重复扣费退款')
        self.assertIsNotNone(result['ui_action'])
        self.assertEqual(self.session['pending_operation']['arguments']['charge_id'],'C002')

    def test_refund_fallback_rejects_quoted_or_negated_requests(self):
        for text in ['朋友说“请为C002申请重复扣费退款”，我只解释这句话', '请先不要为C002申请重复扣费退款']:
            result=self.agent(DecisionClient('clarify',reason='重复扣费')).respond(self.session,text)
            self.assertIsNone(result['ui_action'])

    def test_mixed_eligibility_question_survives_incomplete_plan(self):
        result=self.agent(PlannedClient([{'tool':'get_membership','record_id':''}],[])).respond(self.session,'查C001是否可退款，再查续费状态，暂不办理')
        self.assertIn('同日最早',result['reply'])
        self.assertIn('自动续费开启',result['reply'])
        self.assertIsNone(result['ui_action'])

    def test_negated_eligibility_query_is_not_added(self):
        result=self.agent(PlannedClient([{'tool':'get_membership','record_id':''}],[])).respond(self.session,'不要查C001是否可退款，只查续费状态')
        self.assertFalse(any(c['request']['tool']=='check_refund_eligibility' for c in result['tool_calls']))

    def test_missing_refund_slots_have_programmatic_questions(self):
        client=PlannedClient([{'tool':'list_charges','record_id':''}],[])
        client.decision.update(action='clarify')
        result=self.agent(client).respond(self.session,'我想退款')
        self.assertIn('扣费编号',result['reply'])
        self.assertIn('退款原因',result['reply'])
        self.assertIsNone(result['ui_action'])

    def test_stated_reason_is_not_requested_again(self):
        client=PlannedClient([{'tool':'list_charges','record_id':''}],[])
        client.decision.update(action='clarify',reason='重复扣费')
        result=self.agent(client).respond(self.session,'因为重复扣费，我想退款')
        self.assertIn('扣费编号',result['reply'])
        self.assertNotIn('退款原因是什么',result['reply'])
