import unittest
import test_post_final_review as support
from test_query_coverage import PlannedClient
from app.db import get_connection
from app.presentation import assess_reply

class RenewalDirectionTests(unittest.TestCase):
    setUp=support.PostFinalTests.setUp
    agent=support.PostFinalTests.agent

    def test_open_request_must_not_prepare_close_even_if_model_misroutes(self):
        client=PlannedClient([],[])
        client.decision.update(action='cancel_renewal',explicit_request=True)
        agent=self.agent(client)
        for question in ['帮我开启自动续费','确认开启']:
            result=agent.respond(self.session,question)
            self.assertIsNone(result['ui_action'])
            self.assertIn('不支持开启',result['reply'])
            self.assertFalse(any(c['request']['tool']=='prepare_cancel_renewal' for c in result['tool_calls']))
        conn=get_connection(self.db)
        try:
            self.assertEqual(1,conn.execute("SELECT auto_renew FROM memberships WHERE membership_id='M001'").fetchone()[0])
            self.assertEqual(0,conn.execute('SELECT COUNT(*) FROM audit_events').fetchone()[0])
        finally: conn.close()

    def test_expression_cannot_invent_activation_capability(self):
        self.assertFalse(assess_reply('开启续费可以办理，确认后执行。','当前不支持开启自动续费。',[])['accepted'])
        self.assertTrue(assess_reply('当前不支持开启自动续费。','当前不支持开启自动续费。',[])['accepted'])
