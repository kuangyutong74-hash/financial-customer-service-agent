import unittest
from datetime import datetime

import test_post_final_review as support
from test_query_coverage import PlannedClient
from app.add_demo_users import add_demo_users
from app.membership import query_entitlements
from app.session import create_session


class FuturePeriodReplyTests(unittest.TestCase):
    setUp = support.PostFinalTests.setUp
    agent = support.PostFinalTests.agent

    def test_registered_period_activation_is_distinct_from_renewal(self):
        add_demo_users(self.db)
        session = create_session('U104')
        client = PlannedClient([{'tool':'get_entitlements','record_id':''}], [])
        result = self.agent(client).respond(session, '如果这条已经登记的会员周期到了开始时间，高级权益会按记录生效吗？这和自动续费有什么区别？')
        self.assertIn('记录不变', result['reply'])
        self.assertIn('按记录生效', result['reply'])
        self.assertIn('不依赖自动续费', result['reply'])
        self.assertIn('不会触发扣费', result['reply'])
        self.assertIsNone(result['ui_action'])

    def test_exact_period_boundaries_do_not_depend_on_renewal_switch(self):
        add_demo_users(self.db)
        for moment, plan in [('2026-12-31T23:59:59+08:00','basic'),
                             ('2027-01-01T00:00:00+08:00','premium'),
                             ('2027-01-31T23:59:59+08:00','premium'),
                             ('2027-02-01T00:00:00+08:00','basic')]:
            ent = query_entitlements('U104', self.db, datetime.fromisoformat(moment))
            self.assertFalse(ent['auto_renew'])
            self.assertEqual(plan, ent['effective_plan_id'])
