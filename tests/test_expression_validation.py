import unittest
from app.presentation import assess_reply
import test_post_final_review as support
from test_query_coverage import PlannedClient


def call(name,data):
    return {'request':{'tool':name},'result':{'ok':True,'data':data}}


class StructuredValidationTests(unittest.TestCase):
    def test_standalone_clock_is_validated_as_time_not_quantity(self):
        calls=[call('list_charges',{'charges':[{'charge_id':'C004','amount_fen':2900,'charged_at':'2026-12-01T09:00:00+08:00'},{'charge_id':'C003','amount_fen':2900,'charged_at':'2026-12-01T11:00:00+08:00'}]})]
        self.assertTrue(assess_reply('九点那笔是C004，另有C003同日11:00扣费，均为29元。','',calls)['accepted'])
        self.assertTrue(assess_reply('早上9点那笔是C004，29元。','',calls)['accepted'])
        self.assertFalse(assess_reply('C004是早上9点半扣费。','',calls)['accepted'])
        self.assertFalse(assess_reply('C004是10:00扣费。','',calls)['accepted'])
        self.assertFalse(assess_reply('C004是09:00扣费，金额11元。','',calls)['accepted'])
    def test_expression_stage_does_not_deny_product_capability(self):
        self.assertEqual(['unsupported_capability_denial'],assess_reply('我只能查询，不能直接帮你关闭续费。','',[])['reasons'])
        self.assertTrue(assess_reply('可以帮你准备关闭自动续费，确认后才执行。','',[])['accepted'])
        self.assertTrue(assess_reply('未经确认，不能直接关闭自动续费。','',[])['accepted'])
    def test_equivalent_exclusive_end_date_is_allowed_but_other_dates_are_not(self):
        calls=[call('get_entitlements',{'period_start':'2026-12-01T00:00:00+08:00','period_end':'2027-01-01T00:00:00+08:00'})]
        self.assertTrue(assess_reply('可以用到2026年12月31日。','周期至2027-01-01T00:00:00+08:00',calls)['accepted'])
        self.assertTrue(assess_reply('可以用到2026 年 12 月 31 日。','',calls)['accepted'])
        self.assertTrue(assess_reply('可以用到12月31日。','',calls)['accepted'])
        self.assertEqual(['unsupported_date'],assess_reply('可以用到2026年1月12日。','2026-12-01T00:00:00+08:00',calls)['reasons'])
        self.assertFalse(assess_reply('可以用到2026年12月31日23:59。','',calls)['accepted'])
        self.assertEqual(['unsupported_number'],assess_reply('可以用到2026年12月31日，会员费31元。','',calls)['reasons'])

    def test_uuid_is_validated_as_identifier_not_new_amount(self):
        ticket='T-dd70eeff-54ef-4555-a8d8-ede317886fa6'
        calls=[call('get_ticket',{'ticket_id':ticket,'summary':'退款进度核查','status':'open'})]
        self.assertTrue(assess_reply('工单'+ticket+'核查退款进度核查，目前等待处理。','',calls)['accepted'])
        self.assertEqual(['unknown_record'],assess_reply('工单T-dd70eeff-54ef-4555-a8d8-ede317886fa7核查退款进度核查。','',calls)['reasons'])

    def test_same_turn_refund_does_not_imply_saved_ticket_link(self):
        ticket=call('get_ticket',{'ticket_id':'T123','summary':'核查退款进度','known_facts':'[]','pending_items':'[]','status':'open'})
        refund=call('get_refund',{'refund_id':'R002','charge_id':'C003','status':'processing'})
        reply='工单里已经关联了退款R002和扣费C003。'
        self.assertEqual(['unverified_ticket_content'],assess_reply(reply,'',[ticket,refund],'要重新说一遍吗')['reasons'])
        ticket['result']['data']['known_facts']='["R002对应C003"]'
        self.assertTrue(assess_reply(reply,'',[ticket,refund],'要重新说一遍吗')['accepted'])
        self.assertEqual(['unverified_human_acceptance'],assess_reply('人工还没接手，R002对应C003。','',[ticket,refund],'要重复吗')['reasons'])
        ticket['result']['data']['known_facts']='[]'
        self.assertEqual(['unverified_ticket_content'],assess_reply('工单已关联R002，没有到账。C003。','',[ticket,refund],'要重复吗')['reasons'])
        self.assertTrue(assess_reply('工单尚未记录R002，R002对应C003。','',[ticket,refund],'退款编号写进工单了吗')['accepted'])


class RepairTests(unittest.TestCase):
    setUp=support.PostFinalTests.setUp
    agent=support.PostFinalTests.agent

    def test_validation_feedback_repairs_without_executing_business(self):
        class Client(PlannedClient):
            def __init__(self):
                super().__init__([{'tool':'get_membership','record_id':''}],[])
                self.inputs=[]
            def compose_reply(self,evidence):
                import copy
                self.inputs.append(copy.deepcopy(evidence))
                text='会员费99元。' if len(self.inputs)==1 else '你的自动续费开启，会员费29元。'
                return {'choices':[{'message':{'content':text}}]}
        client=Client()
        result=self.agent(client).respond(self.session,'查一下自动续费')
        self.assertEqual(2,len(client.inputs))
        self.assertEqual(['unsupported_number'],client.inputs[1]['repair']['reasons'])
        self.assertIn('会员费29元',result['reply'])
        self.assertIsNone(result['ui_action'])
        self.assertEqual(['get_membership'],[c['request']['tool'] for c in result['tool_calls']])

    def test_bounded_failure_uses_compact_verified_fallback(self):
        class Client(PlannedClient):
            count=0
            def compose_reply(self,evidence):
                self.count+=1
                return {'choices':[{'message':{'content':'会员费999元。'}}]}
        client=Client([{'tool':'get_membership','record_id':''},{'tool':'get_entitlements','record_id':''}],[])
        result=self.agent(client).respond(self.session,'我不想续费，但本月还能继续用吗？')
        self.assertEqual(2,client.count)
        self.assertIn('仍有效',result['reply'])
        self.assertNotIn('999',result['reply'])
        self.assertNotIn('T00:00',result['reply'])
        self.assertLess(len(result['reply']),300)

    def test_answered_readonly_plan_is_not_silenced_by_clarify_label(self):
        class Client(PlannedClient):
            def __init__(self):
                super().__init__([{'tool':'get_entitlements','record_id':''}],[])
                self.decision['action']='clarify'
            def complete(self,messages,tools):
                return {'choices':[{'message':{'content':'已经查询到会员周期。'}}]}
            def compose_reply(self,evidence):
                return {'choices':[{'message':{'content':'可以继续用到2027年1月1日0点前，本期权益不受关闭续费影响。'}}]}
        result=self.agent(Client()).respond(self.session,'不续费了，本月还能用吗？')
        self.assertEqual('可以继续用到2027年1月1日0点前，本期权益不受关闭续费影响。',result['reply'])


class PreparationIntentReviewTests(unittest.TestCase):
    setUp=support.PostFinalTests.setUp
    agent=support.PostFinalTests.agent

    def client(self,mode):
        from test_service_decisions import DecisionClient
        class Client(DecisionClient):
            def review_preparation(self,messages,action):
                self.reviewed_action=action
                return {'mode':mode}
        return Client('cancel_renewal')

    def test_consequence_question_does_not_prepare_even_when_router_says_request(self):
        result=self.agent(self.client('consult')).respond(self.session,'我停掉下一次续费，已经付钱的这段时间会一起没了吗？')
        self.assertIsNone(result['ui_action'])
        self.assertIsNone(self.session['pending_operation'])
        self.assertTrue(any(c['request']['tool']=='get_entitlements' for c in result['tool_calls']))
        self.assertFalse(any(c['request']['tool'].startswith('prepare_') for c in result['tool_calls']))

    def test_explicit_request_still_prepares_but_never_executes(self):
        result=self.agent(self.client('request')).respond(self.session,'请关闭自动续费')
        self.assertIsNotNone(result['ui_action'])
        self.assertEqual('cancel_auto_renew',self.session['pending_operation']['tool'])

    def test_uncertainty_fails_closed(self):
        result=self.agent(self.client('uncertain')).respond(self.session,'先这样吧')
        self.assertIsNone(result['ui_action'])
        self.assertIsNone(self.session['pending_operation'])
        self.assertIn('先咨询还是开始办理',result['reply'])
