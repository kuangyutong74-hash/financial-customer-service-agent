import unittest
from app.presentation import customer_text, checked_reply
import test_post_final_review as support
from test_query_coverage import PlannedClient
from test_service_decisions import DecisionClient


class ExpressiveClient(PlannedClient):
    def __init__(self, text, tool_calls=None):
        super().__init__([{'tool':'get_membership','record_id':''}], [])
        self.text,self.tool_calls,self.seen=text,tool_calls,None

    def compose_reply(self, evidence):
        self.seen=evidence
        return {'choices':[{'message':{'content':self.text,'tool_calls':self.tool_calls}}]}


class CustomerExpressionTests(unittest.TestCase):
    setUp=support.PostFinalTests.setUp
    agent=support.PostFinalTests.agent

    def test_grounded_expression_reaches_customer(self):
        client=ExpressiveClient('查过了，你的自动续费还开着。')
        result=self.agent(client).respond(self.session,'我的自动续费还开着吗')
        self.assertEqual(result['reply'],client.text)
        self.assertEqual(client.seen['latest_question'],'我的自动续费还开着吗')
        self.assertEqual(client.seen['verified_calls'][0]['request']['tool'],'get_membership')

    def test_non_record_query_ignores_model_membership_parameter(self):
        client=PlannedClient([{'tool':'get_membership','record_id':'M001'}],[])
        result=self.agent(client).respond(self.session,'我现在自动续费还开着吗')
        self.assertIsNone(result['error_code'])
        self.assertIn('自动续费开启',result['reply'])
        self.assertEqual(result['tool_calls'][0]['request']['arguments'],{})

    def test_invented_amount_or_record_falls_back_to_verified_facts(self):
        for text in ['你的会员费是99元。','退款申请R9999已经到账。','我已帮你关闭自动续费。','你的自动续费已经关闭。']:
            result=self.agent(ExpressiveClient(text)).respond(self.session,'查续费状态')
            self.assertIn('自动续费开启',result['reply'])
            self.assertNotEqual(result['reply'],text)

    def test_expression_cannot_call_tools(self):
        result=self.agent(ExpressiveClient('办理完成',[{'function':{'name':'submit_refund'}}])).respond(self.session,'查续费状态')
        self.assertIn('自动续费开启',result['reply'])
        self.assertIsNone(result['ui_action'])

    def test_preparation_skips_expression_stage(self):
        class Client(DecisionClient):
            def compose_reply(self, evidence):
                raise AssertionError('Must preserve program confirmation')
        result=self.agent(Client('cancel_renewal')).respond(self.session,'请关闭自动续费')
        self.assertIsNotNone(result['ui_action'])
        self.assertIn('请确认办理内容',result['reply'])

    def test_only_internal_codes_are_hidden(self):
        text=customer_text('C001不能自动退。[REF-01]\n依据：[PLAN-STANDARD] [MEM-CYCLE]\n可查R002与T003。')
        self.assertNotIn('REF-01',text)
        self.assertNotIn('PLAN-',text)
        self.assertIn('C001',text)
        self.assertIn('R002',text)
        self.assertIn('T003',text)

    def test_pending_refund_cannot_be_rephrased_as_paid(self):
        call={'request':{'tool':'get_refund'},'result':{'ok':True,'data':{'refund_id':'R001','charge_id':'C002','status':'processing'}}}
        self.assertIsNone(checked_reply('R001关联C002，退款已经到账。','R001 C002 processing',[call]))
        self.assertIsNotNone(checked_reply('R001关联C002，目前仍在处理，尚未确认到账。','R001 C002 processing',[call]))
