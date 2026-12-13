import unittest
import json
import test_post_final_review as support
from test_query_coverage import PlannedClient
from app.session import create_session
from app.db import get_connection

class AccountHistoryTests(unittest.TestCase):
    setUp=support.PostFinalTests.setUp
    agent=support.PostFinalTests.agent

    def seed_tickets(self,count):
        conn=get_connection(self.db)
        with conn:
            for i in range(count):
                conn.execute('INSERT INTO tickets VALUES (?,?,?,?,?,?,?,?)',('T-h'+str(i),'U002','billing','核查退款'+str(i),'[]','[]','open','2026-12-01T10:00:00+08:00'))
        conn.close()

    def test_new_conversation_can_query_existing_refund_without_id(self):
        session=create_session('U002')
        result=self.agent(PlannedClient([],[])).respond(session,'我之前申请的退款现在什么状态了')
        self.assertIn('R002',result['reply'])
        self.assertIn('C003',result['reply'])
        self.assertIn('处理中',result['reply'])
        self.assertIsNone(result['ui_action'])

    def test_ticket_total_is_not_display_limit_and_account_isolation(self):
        self.seed_tickets(12)
        client=PlannedClient([{'tool':'list_tickets','record_id':''}],[])
        agent=self.agent(client)
        result=agent.respond(create_session('U002'),'我申请过几个人工工单')
        self.assertIn('12',result['reply'])
        result=agent.respond(create_session('U001'),'我申请过几个人工工单')
        self.assertIn('0',result['reply'])
        self.assertNotIn('T-h',result['reply'])

    def test_multiple_refunds_are_listed_without_selecting_one(self):
        conn=get_connection(self.db)
        with conn: conn.execute('INSERT INTO refunds VALUES (?,?,?,?,?,?)',('R-other','U002','C004','异议','submitted','2026-12-02T10:00:00+08:00'))
        conn.close()
        session=create_session('U002')
        result=self.agent(PlannedClient([],[])).respond(session,'查询我的退款进度')
        self.assertIn('R002',result['reply'])
        self.assertIn('R-other',result['reply'])
        self.assertIsNone(session['known_facts']['refund_id'])
        self.assertIsNone(result['ui_action'])

    def test_history_count_works_while_a_draft_is_active(self):
        self.seed_tickets(2)
        class Client(PlannedClient):
            def __init__(self): super().__init__([],[])
            def draft_handoff(self,evidence):
                return {'draft':{'turn_kind':'saved_record_query','target_basis':'unspecified','target_quote':'','issue_quote':'','outcome_quote':''}}
        session=create_session('U002')
        session.update(handoff_draft={'status':'ready'},handoff_draft_active=True)
        result=self.agent(Client()).respond(session,'我申请过几个人工工单')
        self.assertIn('2 个人工工单',result['reply'])
        self.assertTrue(any(c['request']['tool']=='list_tickets' for c in result['tool_calls']))
        self.assertIsNone(result['ui_action'])

    def test_list_order_and_correction_resolve_without_retyping_id(self):
        self.seed_tickets(2)
        session=create_session('U002');client=PlannedClient([{'tool':'list_tickets','record_id':''}],[]);agent=self.agent(client)
        agent.respond(session,'列出我的人工工单')
        client.decision.update(query_tasks=[{'tool':'get_ticket','record_id':''}])
        for question,expected in [('第一条工单里具体记录了什么','T-h1'),('我说错了，看第二条，第一条先不管。','T-h0')]:
            result=agent.respond(session,question)
            queried=[c['request']['arguments'].get('ticket_id') for c in result['tool_calls'] if c['request']['tool']=='get_ticket']
            self.assertEqual([expected],queried)
            self.assertIn(expected,result['reply'])
            self.assertIsNone(result['ui_action'])

    def test_list_reference_survives_restore_and_does_not_cross_accounts(self):
        self.seed_tickets(2)
        from app import chat_history
        session=create_session('U002');agent=self.agent(PlannedClient([{'tool':'list_tickets','record_id':''}],[]))
        agent.respond(session,'列出我的人工工单')
        workspace=chat_history.new_workspace()
        chat_history.save(self.db,workspace,session,[])
        session=chat_history.load(self.db,workspace,session['session_id'],'U002')['session']
        result=agent.respond(session,'第一条工单里具体记录了什么')
        self.assertIn('T-h1',result['reply'])
        result=agent.respond(session,'看第九条工单')
        self.assertIn('没有唯一定位',result['reply'])
        self.assertFalse(any(c['request']['tool']=='get_ticket' for c in result['tool_calls']))
        session['actor_id']='U001'
        result=agent.respond(session,'看第二条工单')
        self.assertNotIn('T-h',result['reply'])
        self.assertFalse(any(c['request']['tool']=='get_ticket' for c in result['tool_calls']))
