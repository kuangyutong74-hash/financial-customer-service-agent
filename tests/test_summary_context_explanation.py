import unittest
import test_post_final_review as support
from test_query_coverage import PlannedClient
from app.add_demo_users import add_demo_users
from app.session import create_session
from app.query_guards import summary_limitation_followup


class SummaryContextExplanationTests(unittest.TestCase):
    setUp = support.PostFinalTests.setUp
    agent = support.PostFinalTests.agent

    def test_followup_explains_previous_entitlement_and_data_limit(self):
        add_demo_users(self.db)
        for question in ['那刚才说能看汇总，为什么现在又不能算？',
                         '你前面说支持月度汇总，现在却说算不了，这不是矛盾吗？']:
            session=create_session('U105')
            client=PlannedClient([], ['monthly_summary_data'])
            client.decision['summary_intent']='actual_data'
            agent=self.agent(client)
            agent.respond(session,'那帮我算一下这个月具体收入和支出。')
            result=agent.respond(session,question)
            self.assertIn('刚才',result['reply'])
            self.assertIn('功能权益',result['reply'])
            self.assertIn('没有个人记账流水',result['reply'])
            self.assertIn('不是会员等级或报告次数',result['reply'])
            self.assertNotIn('工单',result['reply'])
            self.assertIsNone(result['ui_action'])

    def test_repeat_after_old_short_reply_keeps_earlier_data_limit(self):
        session=create_session('U001')
        session['messages']=[
            {'role':'user','content':'帮我算本月收入支出'},
            {'role':'assistant','content':'基础版支持月度收支汇总，但没有个人记账流水。'},
            {'role':'user','content':'那刚才说能看汇总，为什么现在又不能算？'},
            {'role':'assistant','content':'月度收支汇总这项权益仍可用，不占用详细分析报告次数。'}]
        result=self.agent(PlannedClient([],['monthly_summary_data'])).respond(session,'那刚才说能看汇总，为什么现在又不能算？')
        self.assertIn('功能权益',result['reply'])
        self.assertIn('没有个人记账流水',result['reply'])

    def test_actual_data_and_mixed_request_are_not_swallowed(self):
        agent=self.agent(PlannedClient([],['monthly_summary_data']))
        result=agent.respond(self.session,'帮我计算这个月实际收入支出')
        self.assertIn('没有个人记账流水',result['reply'])
        self.assertIn('monthly_summary_data',self.session['scope_limits'])
        prior={'role':'assistant','content':'基础版支持月度收支汇总，但没有个人记账流水。'}
        question='那刚才说能看汇总，为什么现在又不能算？'
        self.assertTrue(summary_limitation_followup(question,[prior,{'role':'user','content':question}]))
        self.assertFalse(summary_limitation_followup(question,[{'role':'user','content':question}]))
        self.assertFalse(summary_limitation_followup(question+'再帮我查一下会员扣费。',[prior,{'role':'user','content':question}]))
        self.assertFalse(summary_limitation_followup(question,[prior,
            {'role':'user','content':'换个问题，查会员扣费'},
            {'role':'assistant','content':'查询到会员扣费记录。'},
            {'role':'user','content':question}]))
