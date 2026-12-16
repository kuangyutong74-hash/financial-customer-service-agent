import copy
import unittest
from app.handoff_draft import validate_draft
from app.session import create_session
from app.db import get_connection
import test_post_final_review as support
from test_query_coverage import PlannedClient


class HandoffDraftTests(unittest.TestCase):
    setUp=support.PostFinalTests.setUp
    agent=support.PostFinalTests.agent

    def setup_case(self):
        self.session=create_session('U002')
        self.issue='我对早上九点那笔会员扣费有疑问，不记得自己开通过。'
        self.agent_under_test=self.agent(PlannedClient([{'tool':'list_charges','record_id':''}],[]))
        self.agent_under_test.respond(self.session,self.issue)
        self.charges=self.session['charge_query_context']['charges']

    def raw(self):
        return {'turn_kind':'preview','target_basis':'clock_time','target_quote':self.issue,'issue_quote':self.issue,'outcome_quote':''}

    def test_preview_without_handoff_keyword_preserves_issue_through_confirmation(self):
        issue = '我对 C003 的会员扣费有异议，不记得自己开通过。先整理已知信息和待查事项，别提交。'
        prepare = '请把刚才整理的内容准备成人工核查申请，我确认后再提交。'
        class Client(PlannedClient):
            def __init__(self):
                super().__init__([], [])
                self.decision.update(action='handoff', explicit_request=True, charge_id='C003')
                self.extractions = []
            def draft_handoff(self, evidence):
                self.extractions.append(evidence['user_messages'][-1])
                return {'draft': {'turn_kind': 'prepare_request' if evidence['user_messages'][-1] == prepare else 'preview',
                                 'target_basis': 'explicit_id', 'target_quote': 'C003',
                                 'issue_quote': '不记得自己开通过', 'outcome_quote': ''}}
            def review_preparation(self, messages, action):
                return {'mode': 'request'}
        client = Client()
        session = create_session('U002')
        agent = self.agent(client)
        preview = agent.respond(session, issue)
        self.assertEqual([issue], client.extractions)
        self.assertIsNone(preview['ui_action'])
        self.assertIn('你的反馈（尚未核实）', preview['reply'])
        self.assertIn('C003', preview['reply'])
        prepared = agent.respond(session, prepare)
        self.assertIsNotNone(prepared['ui_action'])
        self.assertIn('不记得自己开通过', prepared['ui_action']['summary'])
        self.assertIn('C003', prepared['ui_action']['summary'])
        self.assertNotIn(prepare, session['pending_operation']['arguments']['summary'])
        conn = get_connection(self.db)
        try:
            self.assertEqual(0, conn.execute('SELECT COUNT(*) FROM tickets WHERE user_id=?', ('U002',)).fetchone()[0])
        finally:
            conn.close()
        agent.confirm(session, prepared['ui_action']['confirmation_id'])
        conn = get_connection(self.db)
        try:
            row = conn.execute('SELECT * FROM tickets WHERE user_id=?', ('U002',)).fetchone()
            self.assertIn('C003', row['summary'])
            self.assertIn('不记得自己开通过', row['summary'])
            self.assertIn('C003', row['known_facts'])
            self.assertIn('不记得自己开通过', row['pending_items'])
        finally:
            conn.close()

    def test_referential_prepare_recovers_when_previous_turn_has_no_draft(self):
        issue = '我对 C003 的会员扣费有异议，不记得自己开通过。'
        class Client(PlannedClient):
            def __init__(self):
                super().__init__([], [])
                self.decision.update(action='handoff', explicit_request=True, charge_id='C003')
            def draft_handoff(self, evidence):
                return {'draft': {'turn_kind':'prepare_request', 'target_basis':'explicit_id',
                                 'target_quote':'C003', 'issue_quote':issue, 'outcome_quote':''}}
        session = create_session('U002')
        session['messages'] = [{'role':'user', 'content':issue}]
        prepared = self.agent(Client()).respond(session, '请把刚才整理的内容准备成人工核查申请，我确认后再提交。')
        self.assertIsNotNone(prepared['ui_action'])
        self.assertIn('不记得自己开通过', session['pending_operation']['arguments']['summary'])

    def test_fresh_conversation_checks_explicit_charge_before_preparing(self):
        issue='我对 C001 这笔扣费有异议，不记得自己开通过，请先整理人工核查信息'
        class Client(PlannedClient):
            def __init__(self): super().__init__([],[])
            def draft_handoff(self,evidence):
                return {'draft':{'turn_kind':'preview','target_basis':'explicit_id','target_quote':'C001','issue_quote':issue,'outcome_quote':''}}
            def review_preparation(self,messages,action): return {'mode':'request'}
        session=create_session('U001');agent=self.agent(Client())
        result=agent.respond(session,issue)
        self.assertEqual('C001',(session['handoff_draft'].get('charge') or {}).get('charge_id'))
        self.assertEqual([],session['handoff_draft']['missing_information'])
        self.assertIsNone(result['ui_action'])
        result=agent.respond(session,'帮我准备人工核查申请，我确认后再提交')
        self.assertIsNotNone(result['ui_action'])
        self.assertIn('C001',result['reply'])

    def test_fresh_draft_does_not_accept_other_users_charge(self):
        issue='我对 C003 这笔扣费有异议，请先整理人工核查信息'
        class Client(PlannedClient):
            def __init__(self): super().__init__([],[])
            def draft_handoff(self,evidence):
                return {'draft':{'turn_kind':'preview','target_basis':'explicit_id','target_quote':'C003','issue_quote':issue,'outcome_quote':''}}
        session=create_session('U001');agent=self.agent(Client())
        result=agent.respond(session,issue)
        self.assertIsNone(session['handoff_draft']['charge'])
        self.assertTrue(session['handoff_draft']['missing_information'])
        self.assertIsNone(result['ui_action'])

    def test_preview_keeps_unknown_refund_and_specific_source_limitation(self):
        issue='那帮我查 C001 当时是在哪台手机上开通的。'
        class Client(PlannedClient):
            def __init__(self): super().__init__([],[])
            def draft_handoff(self,evidence):
                return {'draft':{'turn_kind':'preview','target_basis':'explicit_id','target_quote':'C001','issue_quote':issue,'outcome_quote':''}}
        session=create_session('U001')
        session['messages']=[{'role':'user','content':'查一下退款 R999 的进度。'},{'role':'user','content':issue}]
        result=self.agent(Client()).respond(session,'找人工核实，先整理已知信息和待查事项，别提交')
        self.assertIn('R999',result['reply'])
        self.assertIn('未找到',result['reply'])
        self.assertIn('未核实',result['reply'])
        self.assertIn('开通设备',result['reply'])
        self.assertTrue(session['handoff_draft'].get('pending_items'))
        self.assertIsNone(result['ui_action'])
        result=self.agent(Client()).respond(session,'请帮我准备人工核查申请，我确认后再提交')
        self.assertIsNotNone(result['ui_action'])
        self.assertIn('R999',result['reply'])
        self.assertIn('开通设备',result['reply'])

    def test_quoted_issue_and_time_make_complete_draft_without_outcome(self):
        self.setup_case()
        draft=validate_draft(self.raw(),self.session,self.charges)
        self.assertEqual('C004',draft['charge']['charge_id'])
        self.assertEqual([],draft['missing_information'])
        self.assertEqual(self.issue,draft['issue'])

    def test_correction_excludes_negative_identifier(self):
        self.setup_case()
        text='我刚才说的是 C004，不是 C003，别弄混'
        self.session['messages'].append({'role':'user','content':text})
        raw={**self.raw(),'target_basis':'explicit_id','target_quote':text}
        self.assertEqual('C004',validate_draft(raw,self.session,self.charges)['charge']['charge_id'])

    def test_unquoted_issue_is_rejected(self):
        self.setup_case()
        with self.assertRaises(ValueError):
            validate_draft({**self.raw(),'issue_quote':'我要求立即全额退款并赔偿'},self.session,self.charges)

    def test_relative_charge_with_intervening_verb_is_resolved(self):
        self.setup_case()
        text='我要退后面扣的那笔会员费，原因是重复扣费'
        self.session['messages'].append({'role':'user','content':text})
        raw={**self.raw(),'target_basis':'relative_order','target_quote':'后面扣的那笔会员费','issue_quote':text}
        draft=validate_draft(raw,self.session,self.charges)
        self.assertEqual('C003',(draft.get('charge') or {}).get('charge_id'))
        self.assertEqual([],draft['missing_information'])

    def test_explicit_prepare_is_reviewed_even_if_extractor_keeps_old_turn_kind(self):
        self.setup_case()
        text='我要退后面扣的那笔会员费，原因是重复扣费'
        issue='我想找人工查查为什么还没到账'
        self.session['messages'] += [{'role':'user','content':text},{'role':'user','content':issue}]
        self.session['known_facts']['refund_id']={'value':'R002','verified':True,'source':'tool'}
        outer=self
        class Client(PlannedClient):
            def __init__(self): super().__init__([],[])
            def draft_handoff(self,evidence):
                return {'draft':{**outer.raw(),'turn_kind':'ask_missing','target_basis':'relative_order','target_quote':'后面扣的那笔会员费','issue_quote':issue}}
            def review_preparation(self,messages,action): return {'mode':'request'}
        self.agent_under_test.client=Client()
        result=self.agent_under_test.respond(self.session,'先整理给人工看，别提交')
        self.assertIsNone(result['ui_action'])
        result=self.agent_under_test.respond(self.session,'好，帮我准备人工核查申请，我确认后再提交')
        self.assertIsNotNone(result['ui_action'])
        self.assertIn('C003',result['reply'])
        self.assertIn('R002',result['reply'])
        connection=get_connection(self.db)
        try: self.assertEqual(0,connection.execute('SELECT COUNT(*) FROM tickets').fetchone()[0])
        finally: connection.close()

    def test_ambiguous_clock_does_not_select_one_record(self):
        self.setup_case()
        charges=copy.deepcopy(self.charges)
        charges[0]['charged_at']=charges[1]['charged_at']='2026-12-01T09:00:00+08:00'
        draft=validate_draft(self.raw(),self.session,charges)
        self.assertIsNone(draft['charge'])
        self.assertIn('希望核查哪一笔扣费',draft['missing_information'])

    def test_preview_correction_and_missing_question_keep_same_draft(self):
        self.setup_case()
        outer=self
        class Client(PlannedClient):
            def __init__(self): super().__init__([],[])
            def draft_handoff(self,evidence):
                latest=evidence['user_messages'][-1]
                raw=outer.raw()
                if '不是 C003' in latest:
                    raw.update(turn_kind='correction',target_basis='explicit_id',target_quote=latest)
                elif '补什么' in latest:
                    raw.update(turn_kind='ask_missing',target_basis='explicit_id',target_quote='C004')
                elif '查报告' in latest: raw.update(turn_kind='new_topic')
                elif '准备核查申请' in latest: raw.update(turn_kind='prepare_request')
                return {'draft':raw}
        self.agent_under_test.client=Client()
        result=self.agent_under_test.respond(self.session,'我想让人工核查，但你先把要交过去的信息整理给我看，别提交。')
        self.assertIn('C004',result['reply'])
        self.assertIn('不记得自己开通过',result['reply'])
        self.assertNotIn('还需补充',result['reply'])
        self.agent_under_test.respond(self.session,'我刚才说的是 C004，不是 C003，别弄混')
        result=self.agent_under_test.respond(self.session,'还需要我补什么？已有的金额和时间就别让我再填了')
        self.assertIn('目前没有需要你再补的必填信息',result['reply'])
        self.assertEqual('C004',self.session['handoff_draft']['charge']['charge_id'])
        self.assertIsNone(result['ui_action'])
        connection=get_connection(self.db)
        try: self.assertEqual(0,connection.execute('SELECT COUNT(*) FROM tickets').fetchone()[0])
        finally: connection.close()
        result=self.agent_under_test.respond(self.session,'请为 C004 准备核查申请，供我确认')
        self.assertIsNotNone(result['ui_action'])
        self.assertIn('C004',result['ui_action']['summary'])
        self.assertIn('不记得自己开通过',result['ui_action']['summary'])
        self.assertNotIn('C003',result['reply'])
        self.assertNotIn('amount_fen',result['reply'])
        result=self.agent_under_test.respond(self.session,'先查报告额度，人工以后再说')
        self.assertFalse(self.session['handoff_draft_active'])

    def test_suspended_draft_resumes_without_repeating_handoff_keywords(self):
        self.setup_case()
        outer=self
        class Client(PlannedClient):
            def __init__(self):
                super().__init__([],[])
                self.extractions=[]
            def draft_handoff(self,evidence):
                latest=evidence['user_messages'][-1]
                self.extractions.append(latest)
                raw=outer.raw()
                if '付费' in latest: raw['turn_kind']='new_topic'
                elif '补什么' in latest: raw['turn_kind']='ask_missing'
                return {'draft':raw}
        client=Client()
        self.agent_under_test.client=client
        self.agent_under_test.respond(self.session,'先整理给人工看的信息，别提交')
        self.agent_under_test.respond(self.session,'先问个别的，只看每月收支还需要付费吗')
        self.assertFalse(self.session['handoff_draft_active'])
        message='回到刚才的核查，把整理的信息再给我看看'
        result=self.agent_under_test.respond(self.session,message)
        self.assertIn(message,client.extractions)
        self.assertIn('C004',result['reply'])
        self.assertIn('不记得自己开通过',result['reply'])
        self.assertTrue(self.session['handoff_draft_active'])
        result=self.agent_under_test.respond(self.session,'我还需要补什么？已有的金额、时间和原因别让我再说了')
        self.assertIn('目前没有需要你再补的必填信息',result['reply'])
        self.assertIsNone(result['ui_action'])
