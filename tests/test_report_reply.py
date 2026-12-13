import unittest
import test_post_final_review as support
from test_query_coverage import PlannedClient
from app.query_guards import needs_summary_data
from app.presentation import assess_reply

class ReportReplyTests(unittest.TestCase):
    setUp=support.PostFinalTests.setUp
    agent=support.PostFinalTests.agent

    def test_summary_quota_question_is_not_personal_data_query(self):
        self.assertFalse(needs_summary_data('看每月收支汇总也会扣这个次数吗？'))
        self.assertTrue(needs_summary_data('帮我计算这个月收入和支出各多少'))

    def test_generation_limit_does_not_dump_entitlements(self):
        result=self.agent(PlannedClient([{'tool':'get_entitlements','record_id':''}],['generate_report'])).respond(self.session,'那帮我生成一份这个月的详细报告')
        self.assertIn('无法实际生成报告',result['reply'])
        self.assertIn('剩余',result['reply'])
        self.assertLess(len(result['reply']),180)
        self.assertIsNone(result['ui_action'])

    def test_unverified_report_entry_is_rejected(self):
        draft='本系统无法实际生成报告，没有生成或扣减次数。'
        self.assertFalse(assess_reply('需要你在平台内自行操作生成报告。',draft,[])['accepted'])
        self.assertTrue(assess_reply(draft,draft,[])['accepted'])

    def test_summary_availability_after_exhaustion_is_short_and_not_generation(self):
        client=PlannedClient([{'tool':'get_entitlements','record_id':''},{'tool':'list_plans','record_id':''}],['monthly_summary_data','generate_report'])
        client.decision['summary_intent']='feature_question'
        result=self.agent(client).respond(self.session,'那看月度收支汇总也不行了吗')
        self.assertIsNone(result['error_code'])
        self.assertIn('不占用',result['reply'])
        self.assertIn('仍可用',result['reply'])
        self.assertLess(len(result['reply']),180)
        self.assertNotIn('generate_report',self.session['scope_limits'])
        self.assertNotIn('monthly_summary_data',self.session['scope_limits'])

    def test_feature_question_does_not_suppress_real_cashflow_request(self):
        client=PlannedClient([{'tool':'get_entitlements','record_id':''}],[])
        client.decision['summary_intent']='feature_question'
        result=self.agent(client).respond(self.session,'月度汇总还能看吗？也帮我计算本月收入和支出各多少')
        self.assertIn('monthly_summary_data',self.session['scope_limits'])
        self.assertIn('没有个人记账流水',result['reply'])
