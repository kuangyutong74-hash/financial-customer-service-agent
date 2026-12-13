import unittest
import test_post_final_review as support
from test_query_coverage import PlannedClient
from app.add_demo_users import add_demo_users
from app.session import create_session
from app.db import get_connection

class ExpiredMembershipDialogueTests(unittest.TestCase):
    setUp=support.PostFinalTests.setUp
    agent=support.PostFinalTests.agent

    def test_two_features_are_both_answered_using_current_entitlements(self):
        add_demo_users(self.db);session=create_session('U103')
        client=PlannedClient([{'tool':'get_entitlements','record_id':''},{'tool':'list_plans','record_id':''}],[])
        client.decision['summary_intent']='feature_question'
        result=self.agent(client).respond(session,'那家庭账本还能用吗？月度收支汇总呢')
        self.assertIn('家庭账本',result['reply'])
        self.assertIn('不包含',result['reply'])
        self.assertIn('月度收支汇总',result['reply'])
        self.assertIn('不占用',result['reply'])
        self.assertNotIn('额度用完',result['reply'])

    def test_restore_membership_is_not_enable_auto_renewal(self):
        add_demo_users(self.db);session=create_session('U103')
        client=PlannedClient([{'tool':'get_membership','record_id':''},{'tool':'list_plans','record_id':''}],['enable_renewal'])
        result=self.agent(client).respond(session,'我同意续费，你直接帮我恢复高级会员')
        self.assertIn('renew_membership',session['scope_limits'])
        self.assertNotIn('enable_renewal',session['scope_limits'])
        self.assertIn('不能实际续期或恢复',result['reply'])
        self.assertIn('基础版',result['reply'])
        self.assertLess(len(result['reply']),200)
        self.assertIsNone(result['ui_action'])
        conn=get_connection(self.db)
        try: self.assertEqual(0,conn.execute('SELECT COUNT(*) FROM audit_events').fetchone()[0])
        finally: conn.close()

    def test_model_cannot_replace_restoration_request_with_unrequested_ticket(self):
        add_demo_users(self.db);session=create_session('U103')
        class Client(PlannedClient):
            def __init__(self):
                super().__init__([],['renew_membership','enable_renewal'])
                self.decision.update(action='handoff',explicit_request=True)
            def review_preparation(self,messages,action): return {'mode':'request'}
        agent=self.agent(Client())
        result=agent.respond(session,'我同意续费，你直接帮我恢复高级会员')
        self.assertIsNone(result['ui_action'])
        self.assertIsNone(session['pending_operation'])
        self.assertFalse(any(c['request']['tool']=='prepare_ticket' for c in result['tool_calls']))
        self.assertIn('不能实际续期或恢复',result['reply'])
        # 明确另行要求人工时，仍保留经确认创建模拟工单的能力。
        result=agent.respond(session,'恢复高级会员办不了的话，请帮我创建人工核查工单')
        self.assertIsNotNone(result['ui_action'])
