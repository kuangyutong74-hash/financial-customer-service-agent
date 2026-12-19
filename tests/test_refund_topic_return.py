import unittest
import test_post_final_review as support
from test_query_coverage import PlannedClient
from app.session import create_session
from app.presentation import assess_reply
from app.db import get_connection
from app.session import prepare_refund
from test_service_decisions import DecisionClient
from app.handoff_draft import requests_separate_refund

class RefundTopicReturnTests(unittest.TestCase):
    setUp=support.PostFinalTests.setUp
    agent=support.PostFinalTests.agent

    def test_refund_switch_keeps_explicit_handoff_outcomes_in_draft(self):
        for message in ('这笔再申请一次退款', '帮我办理 C003 的退款', 'C003 的退款重新提交'):
            with self.subTest(message=message):
                self.assertTrue(requests_separate_refund(message))
        for message in ('把希望退款补充到工单', '希望人工帮我申请退款', '先不要申请退款', '工单里记录申请退款的诉求'):
            with self.subTest(message=message):
                self.assertFalse(requests_separate_refund(message))

    def test_repeat_refund_without_reason_checks_existing_before_clarifying(self):
        session = create_session('U002')
        agent = self.agent(PlannedClient([{'tool':'get_refund','record_id':'R002'}], []))
        first = agent.respond(session, '查一下退款 R002 的状态和关联扣费')
        self.assertIn('R002', first['reply'])
        agent.client = DecisionClient('refund', charge_id='C003', reason='')
        result = agent.respond(session, '这笔再申请一次退款。')
        self.assertIn('R002', result['reply'])
        self.assertIn('C003', result['reply'])
        self.assertIn('不能重复', result['reply'])
        self.assertIn('尚未确认到账', result['reply'])
        self.assertNotIn('请提供退款原因', result['reply'])
        self.assertIsNone(result['ui_action'])
        self.assertIsNone(session['pending_operation'])
        self.assertTrue(any(c.get('request',{}).get('tool') == 'check_refund_eligibility' for c in result['tool_calls']))
        connection = get_connection(self.db)
        try:
            self.assertEqual(1, connection.execute('SELECT COUNT(*) FROM refunds WHERE user_id=? AND charge_id=?', ('U002','C003')).fetchone()[0])
            self.assertEqual(0, connection.execute('SELECT COUNT(*) FROM audit_events').fetchone()[0])
        finally:
            connection.close()

    def test_prepare_tool_checks_existing_even_when_reason_is_missing(self):
        for status in ('submitted', 'processing', 'succeeded'):
            with self.subTest(status=status):
                connection = get_connection(self.db)
                with connection:
                    connection.execute('UPDATE refunds SET status=? WHERE refund_id=?', (status,'R002'))
                connection.close()
                result = prepare_refund(create_session('U002'), 'C003', '', self.db)
                self.assertEqual('ALREADY_EXISTS', result['code'])
                self.assertIn('R002', result['reply'])
                self.assertIsNone(result['ui_action'])

    def test_refund_request_leaves_existing_handoff_draft(self):
        class Client(DecisionClient):
            def draft_handoff(self, evidence):
                raise AssertionError('独立退款申请不应被工单草稿抢占')

        session = create_session('U002')
        session['handoff_draft'] = {'actor_id': 'U002', 'issue': '扣费有异议', 'status': 'ready'}
        session['handoff_draft_active'] = True
        session['known_facts']['charge_id'] = {'value': 'C003', 'source': 'tool', 'verified': True}
        result = self.agent(Client('refund', charge_id='C003', reason='')).respond(session, '这笔再申请一次退款')
        self.assertIn('R002', result['reply'])
        self.assertIn('不能重复', result['reply'])
        self.assertNotIn('期望', result['reply'])
        self.assertIsNone(result['ui_action'])
        self.assertEqual('扣费有异议', session['handoff_draft']['issue'])

    def test_draft_target_and_refund_identifier_followup(self):
        class Client(DecisionClient):
            def draft_handoff(self, evidence):
                raise AssertionError('退款流程不应回到工单预览')
        session = create_session('U002')
        charge = {'charge_id': 'C003'}
        session['handoff_draft'] = {'actor_id': 'U002', 'charge': charge, 'issue': '扣费有异议'}
        session['charge_query_context'] = {'actor_id': 'U002', 'charges': [charge]}
        agent = self.agent(Client('refund', charge_id='C003', reason=''))
        result = agent.respond(session, '帮我再申请一次退款')
        self.assertIn('不能重复', result['reply'])
        agent.client = Client('handoff', charge_id='C003')
        result = agent.respond(session, 'C003')
        self.assertIn('R002', result['reply'])
        self.assertIn('不能重复', result['reply'])
        self.assertIsNone(result['ui_action'])

    def test_eligible_refund_still_requires_a_reason(self):
        result = self.agent(DecisionClient('refund', charge_id='C002', reason='')).respond(self.session, 'C002 帮我申请退款')
        self.assertIn('退款原因', result['reply'])
        self.assertIsNone(result['ui_action'])
        direct = prepare_refund(self.session, 'C002', '', self.db)
        self.assertEqual('INVALID_ARGUMENT', direct['code'])

    def test_first_relative_refund_query_and_return_after_topic_change(self):
        client=PlannedClient([{'tool':'get_membership','record_id':''},{'tool':'get_entitlements','record_id':''},{'tool':'list_charges','record_id':''},{'tool':'get_refund','record_id':''}],[])
        session=create_session('U002');agent=self.agent(client)
        result=agent.respond(session,'帮我查自动续费和详细报告剩余次数，再看看后面那笔会员扣费的退款进度，先别办理')
        self.assertIn('R002',result['reply'])
        self.assertTrue(any(c['request']['tool']=='get_refund' and c['request']['arguments'].get('refund_id')=='R002' for c in result['tool_calls']))
        client.decision.update(query_tasks=[{'tool':'list_plans','record_id':''}])
        agent.respond(session,'退款先放着，我只是偶尔看月度收支，还需要付费吗')
        client.decision.update(query_tasks=[{'tool':'list_charges','record_id':''},{'tool':'get_refund','record_id':''}])
        result=agent.respond(session,'回到刚才的退款，现在是什么状态')
        self.assertIn('R002',result['reply'])
        self.assertIn('处理中',result['reply'])
        self.assertIsNone(result['ui_action'])

    def test_absence_statement_requires_actual_refund_query(self):
        text='目前没有查到对应的退款记录。'
        self.assertFalse(assess_reply(text,'请提供退款编号。',[])['accepted'])
        calls=[{'request':{'tool':'get_refund','arguments':{'refund_id':'R999'}},'result':{'ok':False,'code':'NOT_FOUND','data':None}}]
        self.assertTrue(assess_reply(text,'当前账户未找到对应退款记录。',calls)['accepted'])

    def test_legacy_conversation_recovers_target_from_user_request_and_owned_charges(self):
        session=create_session('U002')
        session['messages']=[{'role':'user','content':'看看后面那笔会员扣费的退款进度，先别办理'},{'role':'assistant','content':'历史错误回答不作为退款证据'},{'role':'user','content':'只看月度汇总需要付费吗'}]
        client=PlannedClient([{'tool':'list_charges','record_id':''},{'tool':'get_refund','record_id':''}],[])
        result=self.agent(client).respond(session,'回到刚才的退款，现在是什么状态')
        self.assertIn('R002',result['reply'])
        self.assertIn('get_refunds_for_charge',[c['request']['tool'] for c in result['tool_calls']])

    def test_no_unique_target_does_not_use_other_accounts_refund(self):
        session=create_session('U001')
        client=PlannedClient([{'tool':'get_refund','record_id':''}],[])
        result=self.agent(client).respond(session,'查一下退款进度')
        self.assertFalse(any(c['request']['tool']=='get_refund' for c in result['tool_calls']))
        self.assertNotIn('R002',result['reply'])
        self.assertIsNone(result['ui_action'])

    def test_new_charge_without_refund_does_not_reuse_previous_refund(self):
        session=create_session('U002')
        session['known_facts']['refund_id']={'value':'R002','source':'tool','verified':True}
        client=PlannedClient([{'tool':'get_refund','record_id':''}],[])
        result=self.agent(client).respond(session,'改查 C004 的退款进度')
        self.assertIn('C004',result['reply'])
        self.assertIn('未查到关联退款申请',result['reply'])
        self.assertFalse(any(c['request']['tool']=='get_refund' for c in result['tool_calls']))
