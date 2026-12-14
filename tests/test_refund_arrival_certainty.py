import unittest
import test_post_final_review as support
from test_query_coverage import PlannedClient
from app.presentation import assess_reply
from app.service_replies import query_reply


class RefundArrivalCertaintyTests(unittest.TestCase):
    def evidence(self,status='processing'):
        return [{'request':{'tool':'get_refund'},'result':{'ok':True,'data':{
            'refund_id':'R1041','charge_id':'C1042','status':status}}}]

    def test_observed_overstatement_is_rejected_but_unknown_is_allowed(self):
        bad='退款R1041仍在处理中，还未确认到账，所以还没到你账户。对应C1042。'
        self.assertEqual(['unverified_refund_arrival'],assess_reply(bad,'',self.evidence())['reasons'])
        good='退款R1041仍在处理中，尚未确认到账。对应C1042。'
        self.assertTrue(assess_reply(good,'',self.evidence())['accepted'])

    def test_negative_paraphrases_and_qualified_statements(self):
        for status in ('submitted','processing'):
            for claim in ('还没到账','尚未到账','钱没有回来','还没到你的银行卡','没有到你账户'):
                with self.subTest(status=status,claim=claim):
                    self.assertFalse(assess_reply('R1041对应C1042，'+claim+'。','',self.evidence(status))['accepted'])
        for claim in ('目前不能确认是否到账','不能据此断言没到账','用户反馈没到账，目前尚未确认到账'):
            with self.subTest(claim=claim):
                self.assertTrue(assess_reply('R1041对应C1042，'+claim+'。','',self.evidence())['accepted'])
        self.assertTrue(assess_reply('R1041对应C1042，退款成功。','',self.evidence('succeeded'))['accepted'])

    def test_canonical_submitted_reply_keeps_arrival_uncertain(self):
        text=query_reply(self.evidence('submitted')[0],'查R1041')
        self.assertIn('尚未确认到账',text)


class ArrivalRepairFlowTests(unittest.TestCase):
    setUp=support.PostFinalTests.setUp
    agent=support.PostFinalTests.agent

    def test_bad_expression_receives_repair_and_never_writes(self):
        class Client(PlannedClient):
            def __init__(self):
                super().__init__([{'tool':'get_refund','record_id':'R002'}],[])
                self.inputs=[]
            def compose_reply(self,evidence):
                self.inputs.append(evidence.copy())
                text=('R002对应C003，还未确认到账，所以还没到你账户。' if len(self.inputs)==1
                      else 'R002对应C003，退款处理中，尚未确认到账。')
                return {'choices':[{'message':{'content':text}}]}
        from app.session import create_session
        client=Client();result=self.agent(client).respond(create_session('U002'),'查询R002，为什么还没到？')
        self.assertEqual(2,len(client.inputs))
        self.assertEqual(['unverified_refund_arrival'],client.inputs[1]['repair']['reasons'])
        self.assertIn('尚未确认到账',result['reply'])
        self.assertIsNone(result['ui_action'])
        self.assertFalse(any(c['request']['tool'].startswith('prepare_') for c in result['tool_calls']))
