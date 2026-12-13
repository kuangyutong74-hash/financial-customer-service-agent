import unittest
import test_post_final_review as support
from test_query_coverage import PlannedClient
from app.session import create_session
from app.presentation import assess_reply

class RefundTopicReturnTests(unittest.TestCase):
    setUp=support.PostFinalTests.setUp
    agent=support.PostFinalTests.agent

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
