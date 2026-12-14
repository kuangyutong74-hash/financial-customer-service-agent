import unittest
import test_post_final_review as support
from app.session import create_session
from test_service_decisions import DecisionClient
from test_query_coverage import PlannedClient


class DialogueBoundaryTests(unittest.TestCase):
    setUp = support.PostFinalTests.setUp
    agent = support.PostFinalTests.agent

    def test_family_ledger_question_is_consultation(self):
        result=self.agent(PlannedClient([{'tool':'list_plans','record_id':''}],['change_plan'])).respond(self.session,'如果我想用家庭账本呢？')
        self.assertIn('高级会员',result['reply'])
        self.assertNotIn('套餐比较',result['reply'])
        self.assertNotIn('受限事项',result['reply'])

    def test_stop_does_not_restart_queries(self):
        result=self.agent(PlannedClient([{'tool':'get_refund','record_id':'R002'},{'tool':'list_charges','record_id':''}],[])).respond(self.session,'等一下，先别提交')
        self.assertIn('不提交',result['reply'])
        self.assertEqual([],result['tool_calls'])
        self.assertIsNone(result['ui_action'])

    def test_u002_affirmation_and_existing_refund_followups(self):
        self.session=create_session('U002')
        agent=self.agent(PlannedClient([{'tool':'list_charges','record_id':''}],[]))
        agent.respond(self.session,'查一下会员扣费')
        self.session['messages'].append({'role':'assistant','content':'你想退的是后一笔 C003 吗？确认后我再帮你核对退款条件。'})
        agent.client=DecisionClient('refund_eligibility',charge_id='C003',explicit=False)
        result=agent.respond(self.session,'对')
        self.assertTrue(any(c['request']['tool']=='check_refund_eligibility' for c in result['tool_calls']))
        self.assertEqual('R002',self.session['known_facts']['refund_id']['value'])
        agent.client=PlannedClient([{'tool':'list_charges','record_id':''}],[])
        result=agent.respond(self.session,'现在是什么状态，钱已经到账了吗')
        self.assertIn('R002',result['reply'])
        self.assertIn('C003',result['reply'])
        self.assertTrue(any(c['request']['tool']=='get_refund' for c in result['tool_calls']))
        self.assertIsNone(result['ui_action'])
        agent.client=DecisionClient('clarify',explicit=False)
        result=agent.respond(self.session,'这笔申请对应哪一笔扣费')
        self.assertIn('R002',result['reply'])
        self.assertIn('C003',result['reply'])

    def test_u002_relative_refund_request_keeps_existing_application(self):
        self.session=create_session('U002')
        agent=self.agent(PlannedClient([{'tool':'list_charges','record_id':''}],[]))
        agent.respond(self.session,'查询会员扣费')
        agent.client=DecisionClient('refund',charge_id='C004',reason='重复扣费')
        result=agent.respond(self.session,'我要申请退后面那笔，原因是重复扣费')
        self.assertIn('R002',result['reply'])
        self.assertIn('处理中',result['reply'])
        self.assertNotIn('processing',result['reply'])
        self.assertEqual('R002',self.session['known_facts']['refund_id']['value'])
        self.assertIsNone(result['ui_action'])

    def test_record_fallback_answers_relation_directly_and_formats_time(self):
        from app.service_replies import query_reply
        call={'request':{'tool':'get_refund'},'result':{'ok':True,'data':{
            'refund_id':'R002','charge_id':'C003','status':'processing','created_at':'2026-12-01T10:00:00+08:00'}}}
        self.assertEqual('这笔退款申请 R002 对应的是扣费 C003。',query_reply(call,'这笔申请对应哪笔扣费'))
        reply=query_reply(call,'查询退款状态和申请时间')
        self.assertIn('尚未确认到账',reply)
        self.assertIn('2026年12月01日 10:00',reply)
        self.assertNotIn('processing',reply)
        self.assertNotIn('T10:00',reply)
        call['request']['tool']='get_ticket'
        call['result']['data']={'ticket_id':'T002','summary':'核查扣费原因','status':'processing'}
        reply=query_reply(call,'查工单进度')
        self.assertIn('尚未确认问题已解决',reply)
        self.assertNotIn('核查扣费原因',reply)
        self.assertIn('核查扣费原因', query_reply(call, '查工单核查事项和进度'))
        self.assertNotIn('到账',reply)

    def test_u002_can_query_refund_using_charge_without_refund_id(self):
        self.session=create_session('U002')
        agent=self.agent(PlannedClient([{'tool':'get_refund','record_id':''}],[]))
        result=agent.respond(self.session,'就是 C003 对应的那笔，之前已经申请过退款')
        self.assertIn('R002',result['reply'])
        self.assertIn('C003',result['reply'])
        self.assertNotIn('请提供',result['reply'])
        self.assertIsNone(result['ui_action'])

    def test_charge_id_misclassified_as_refund_id_is_replaced_by_real_relation(self):
        self.session=create_session('U002')
        agent=self.agent(PlannedClient([{'tool':'get_refund','record_id':'C003'}],[]))
        result=agent.respond(self.session,'就是 C003 对应的退款，帮我查一下')
        self.assertIn('R002',result['reply'])
        self.assertIn('C003',result['reply'])
        self.assertNotIn('未找到',result['reply'])
        lookups=[c['request']['arguments'] for c in result['tool_calls'] if c['request']['tool']=='get_refund']
        self.assertEqual([{'refund_id':'R002'}],lookups)

    def test_explicit_separate_refund_query_is_preserved(self):
        self.session=create_session('U002')
        agent=self.agent(PlannedClient([{'tool':'get_refund','record_id':'R999'}],[]))
        result=agent.respond(self.session,'查 C003 对应的退款，再查退款 R999 的状态')
        lookups=[c['request']['arguments']['refund_id'] for c in result['tool_calls'] if c['request']['tool']=='get_refund']
        self.assertIn('R002',lookups)
        self.assertIn('R999',lookups)

    def test_cross_account_charge_does_not_reveal_refund(self):
        agent=self.agent(PlannedClient([{'tool':'get_refund','record_id':''}],[]))
        result=agent.respond(self.session,'查 C003 对应的退款')
        self.assertNotIn('R002',result['reply'])
        self.assertFalse(any(c['request']['tool']=='get_refund' for c in result['tool_calls']))

    def test_handoff_preview_contains_saved_and_supplemental_information(self):
        self.session=create_session('U002')
        agent=self.agent(DecisionClient('handoff'))
        prepared=agent.respond(self.session,'我的退款一直没到账，我想找人工帮我查一下')
        confirmed=agent.confirm(self.session,prepared['ui_action']['confirmation_id'])
        self.assertIn('工单已创建',confirmed['reply'])
        self.assertNotIn('open',confirmed['reply'])
        agent.client=PlannedClient([{'tool':'get_refund','record_id':''}],[])
        agent.respond(self.session,'就是 C003 对应的那笔，之前已经申请过退款')
        result=agent.respond(self.session,'你先把要交给人工的信息给我看看，暂时别提交')
        for text in ['原工单核查事项','原工单已记录信息','待人工核查','R002','C003','没有自动追加']:
            self.assertIn(text,result['reply'])
        self.assertIsNone(result['ui_action'])
        self.assertFalse(any(c.get('request',{}).get('tool','').startswith('prepare_') for c in result['tool_calls']))

    def test_model_failure_acknowledges_existing_ticket(self):
        from app.llm import ModelError
        class FailedClient:
            model='offline-failure'
            def decide_service(self,messages):
                raise ModelError('模型网络请求失败或超时，请检查网络后重试。')
        self.session['known_facts']['ticket_id']={'value':'T-existing','source':'tool','verified':True}
        result=self.agent(FailedClient()).respond(self.session,'就是 C003 对应的那笔，之前已经申请过退款')
        self.assertEqual('MODEL_ERROR',result['error_code'])
        self.assertIn('T-existing',result['reply'])
        self.assertIn('这一轮没有提交新的办理',result['reply'])
        self.assertNotIn('请提出建工单请求',result['reply'])

    def test_explicit_handoff_does_not_require_refund_identifier(self):
        result=self.agent(DecisionClient('clarify',explicit=True)).respond(self.session,'我的退款一直没到账，我想找人工帮我查一下')
        self.assertIsNotNone(result['ui_action'])
        self.assertEqual('create_ticket',self.session['pending_operation']['tool'])
