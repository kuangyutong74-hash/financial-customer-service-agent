import unittest
import test_post_final_review as support
from test_query_coverage import PlannedClient
from app.service_replies import query_reply
from app.session import create_session

class HandoffRecordQueryTests(unittest.TestCase):
    setUp=support.PostFinalTests.setUp
    agent=support.PostFinalTests.agent

    def test_saved_content_does_not_claim_chat_association_was_saved(self):
        call={'request':{'tool':'get_ticket'},'result':{'ok':True,'data':{'ticket_id':'T-old','status':'open','summary':'为什么还没到账','known_facts':['用户反馈：为什么还没到账'],'pending_items':['核实原因']}}}
        text=query_reply(call,'工单里具体记录了什么？关联了哪笔扣费和退款')
        self.assertIn('原工单未记录具体扣费或退款编号',text)
        self.assertIn('用户反馈：为什么还没到账',text)
        call['result']['data']['known_facts'].append('退款 R002 对应扣费 C003')
        text=query_reply(call,'工单里记录了什么')
        self.assertIn('R002',text)
        self.assertNotIn('原工单未记录',text)

    def test_record_query_bypasses_active_draft_and_checks_both_records(self):
        class Client(PlannedClient):
            def __init__(self): super().__init__([],[])
            def draft_handoff(self,evidence): raise AssertionError('record query entered draft flow')
        session=create_session('U002')
        session.update(handoff_draft={'status':'ready'},handoff_draft_active=True)
        session['known_facts']['ticket_id']={'value':'T002','verified':True,'source':'tool'}
        session['known_facts']['refund_id']={'value':'R002','verified':True,'source':'tool'}
        result=self.agent(Client()).respond(session,'所以现在工单创建了，但退款还不代表到账，对吗')
        names=[c['request']['tool'] for c in result['tool_calls']]
        self.assertIn('get_ticket',names)
        self.assertIn('get_refund',names)
        self.assertIsNone(result['ui_action'])

    def test_saved_record_semantic_route_handles_save_and_write_paraphrase(self):
        class Client(PlannedClient):
            def __init__(self): super().__init__([],[])
            def draft_handoff(self,evidence):
                return {'draft':{'turn_kind':'saved_record_query','target_basis':'unspecified','target_quote':'','issue_quote':'','outcome_quote':''}}
        session=create_session('U002')
        session.update(handoff_draft={'status':'ready'},handoff_draft_active=True)
        session['known_facts']['ticket_id']={'value':'T002','verified':True,'source':'tool'}
        session['known_facts']['refund_id']={'value':'R002','verified':True,'source':'tool'}
        result=self.agent(Client()).respond(session,'工单里实际保存了什么？C003 和 R002 已经写进去了吗')
        self.assertNotEqual('handoff_preview',session['current_intent'])
        names=[c['request']['tool'] for c in result['tool_calls']]
        self.assertIn('get_ticket',names)
        self.assertIn('get_refund',names)
        self.assertNotIn('目前没有需要你再补',result['reply'])
        self.assertIsNone(result['ui_action'])
