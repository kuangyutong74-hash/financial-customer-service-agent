import unittest
from datetime import datetime
import test_post_final_review as support
from app.add_demo_users import add_demo_users
from app.membership import query_entitlements
from app.db import get_connection
from app.web_support import demo_users

class DemoUserTests(unittest.TestCase):
    setUp=support.PostFinalTests.setUp

    def snapshot(self):
        conn=get_connection(self.db)
        try:
            return {table:[tuple(row) for row in conn.execute('SELECT * FROM '+table+' ORDER BY 1')] for table in ('users','memberships','charges','refunds','tickets','audit_events','confirmations')}
        finally: conn.close()

    def test_additive_and_repeat_does_not_reset_existing_records(self):
        before=self.snapshot()
        result=add_demo_users(self.db)
        self.assertEqual({f'U{number}' for number in range(101, 113)}, set(result['inserted']))
        self.assertTrue(result['backup'])
        after=self.snapshot()
        for table in before:
            if table in ('users','memberships'):
                self.assertTrue(set(before[table]).issubset(set(after[table])))
            else: self.assertEqual(before[table],after[table])
        self.assertCountEqual(result['inserted'], add_demo_users(self.db)['preserved'])
        self.assertEqual(after,self.snapshot())
        self.assertIn('U105',[u['user_id'] for u in demo_users(self.db)])

    def test_scenarios_and_usage_provenance(self):
        add_demo_users(self.db)
        moment=datetime.fromisoformat('2026-12-13T12:00:00+08:00')
        data={uid:query_entitlements(uid,self.db,moment) for uid in ('U101','U102','U103','U104','U105')}
        self.assertEqual((3,1,2),tuple(data['U101'][k] for k in ('report_quota','reports_used','reports_remaining')))
        self.assertEqual((3,3,0),tuple(data['U102'][k] for k in ('report_quota','reports_used','reports_remaining')))
        self.assertEqual(('expired','basic',0,7),tuple(data['U103'][k] for k in ('period_status','effective_plan_id','reports_used','recorded_period_reports_used')))
        self.assertEqual(('future','preset',0,4),tuple(data['U104'][k] for k in ('period_status','recorded_usage_kind','reports_used','recorded_period_reports_used')))
        self.assertEqual(('basic',0,False),tuple(data['U105'][k] for k in ('effective_plan_id','report_quota','auto_renew')))

    def test_conflict_rolls_back_the_whole_append(self):
        conn=get_connection(self.db)
        with conn: conn.execute("INSERT INTO users VALUES ('U102','原有同名编号')")
        conn.close()
        before=self.snapshot()
        with self.assertRaises(ValueError): add_demo_users(self.db)
        self.assertEqual(before,self.snapshot())
