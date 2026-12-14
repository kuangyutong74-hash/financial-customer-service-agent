"""查询事实不能覆盖具体澄清和已检索规则，也不能放回未经核实的账户结论。"""
import unittest
from unittest.mock import patch
import test_post_final_review as support
from test_agent import FakeClient, response
from test_query_coverage import PlannedClient
from test_service_decisions import DecisionClient


class ReplyCompositionTests(unittest.TestCase):
    setUp = support.PostFinalTests.setUp
    agent = support.PostFinalTests.agent

    def test_current_dialogue_submission_status_is_read_from_operations(self):
        result=self.agent(FakeClient([response('退款还没到账')])).respond(self.session,'我们刚才只是查了条件，还没提交退款，对吧？')
        self.assertIn('这段对话里还没有提交',result['reply'])
        self.assertNotIn('还没到账',result['reply'])
        self.assertTrue(any(c['request']['tool']=='get_session_operations' for c in result['tool_calls']))

    def test_current_dialogue_cannot_deny_a_real_submission(self):
        agent=self.agent(DecisionClient('refund',charge_id='C002',reason='重复扣费'))
        prepared=agent.respond(self.session,'请为C002申请重复扣费退款')
        agent.confirm(self.session,prepared['ui_action']['confirmation_id'])
        agent.client=FakeClient([response('还没提交')])
        result=agent.respond(self.session,'我们刚才还没提交退款，对吧？')
        self.assertIn('已经提交过',result['reply'])
        self.assertNotIn('还没有提交',result['reply'])

    def test_summary_only_consultation_fallback_does_not_dump_all_plans(self):
        result=self.agent(PlannedClient([{'tool':'list_plans','record_id':''}],[])).respond(self.session,'我只是偶尔看一下每月收支，还需要继续买会员吗？')
        self.assertIn('基础版就够用',result['reply'])
        self.assertNotIn('59',result['reply'])

    def test_monthly_summary_renewal_advice_is_not_data_request(self):
        result=self.agent(PlannedClient([{'tool':'list_plans','record_id':''}],['monthly_summary_data'])).respond(self.session,'我只是偶尔看每月收支，还需要续费吗')
        self.assertIn('基础版就够用',result['reply'])
        self.assertNotIn('受限事项',result['reply'])
        self.assertNotIn('59',result['reply'])

    def test_objection_channel_is_grounded_without_creating_ticket(self):
        result=self.agent(FakeClient([response('创建后还是待确认状态')])).respond(self.session,'要是我对前面那笔也有异议，该找谁处理？')
        self.assertIn('只有你点击确认后才会创建',result['reply'])
        self.assertNotIn('创建后还是待确认',result['reply'])
        self.assertIsNone(result['ui_action'])

    def test_membership_end_question_adds_entitlements_query(self):
        result=self.agent(PlannedClient([{'tool':'get_membership','record_id':''}],[])).respond(self.session,'那我现在的会员还能用到什么时候')
        self.assertTrue(any(c['request']['tool']=='get_entitlements' for c in result['tool_calls']))
        self.assertIn('2027-01-01',result['reply'])

    def test_which_charge_can_apply_with_short_wording(self):
        agent=self.agent(PlannedClient([{'tool':'list_charges','record_id':''}],[]))
        agent.respond(self.session,'帮我看看扣费记录')
        result=agent.respond(self.session,'那哪笔可以申请退')
        self.assertEqual([c['request']['arguments']['charge_id'] for c in result['tool_calls'] if c['request']['tool']=='check_refund_eligibility'],['C001','C002'])

    def test_why_first_charge_is_ineligible_without_repeating_refund_word(self):
        agent=self.agent(PlannedClient([{'tool':'list_charges','record_id':''}],[]))
        agent.respond(self.session,'查询扣费记录')
        agent.respond(self.session,'这两笔哪笔能退')
        result=agent.respond(self.session,'前面那笔为什么不行？都是同一天扣的呀')
        self.assertTrue(any(c['request']['tool']=='check_refund_eligibility' and c['request']['arguments']['charge_id']=='C001' for c in result['tool_calls']))
        self.assertIn('同日最早',result['reply'])

    def test_invalid_decision_is_repaired_once_before_business_dispatch(self):
        class OnceInvalid(DecisionClient):
            count=0
            def decide_service(self,messages):
                self.count+=1
                return {'choices':[{'message':{'content':'not structured'}}]} if self.count==1 else super().decide_service(messages)
        client=OnceInvalid('query',explicit=False)
        result=self.agent(client).respond(self.session,'只问规则')
        self.assertIsNone(result['error_code'])
        self.assertEqual(client.count,2)
        self.assertIsNone(result['ui_action'])

    def test_followup_compares_previously_queried_two_charges(self):
        agent=self.agent(PlannedClient([{'tool':'list_charges','record_id':''}],[]))
        agent.respond(self.session,'查一下会员扣费记录')
        agent.client=PlannedClient([{'tool':'list_charges','record_id':''}],[])
        agent.client.decision.update(action='refund_eligibility')
        result=agent.respond(self.session,'这两笔中哪一笔符合重复扣费退款条件？先解释原因，暂时不要办理')
        checked=[c['request']['arguments']['charge_id'] for c in result['tool_calls'] if c['request']['tool']=='check_refund_eligibility']
        self.assertEqual(checked,['C001','C002'])
        self.assertIn('同日最早',result['reply'])
        self.assertIn('C002 可以申请重复扣费退款',result['reply'])
        self.assertIsNone(result['ui_action'])
        self.assertNotIn('本轮工具查询',result['reply'])

    def test_latter_charge_followup_is_read_only(self):
        agent=self.agent(PlannedClient([{'tool':'list_charges','record_id':''}],[]))
        agent.respond(self.session,'查询会员扣费')
        result=agent.respond(self.session,'后一笔能退吗？只查条件')
        checked=[c['request']['arguments']['charge_id'] for c in result['tool_calls'] if c['request']['tool']=='check_refund_eligibility']
        self.assertEqual(checked,['C002'])
        self.assertIsNone(result['ui_action'])

    def test_ambiguous_reference_without_history_asks_instead_of_guessing(self):
        client=DecisionClient('refund_eligibility',explicit=False)
        result=self.agent(client).respond(self.session,'这两笔哪笔能退？先不办理')
        self.assertIn('编号',result['reply'])
        self.assertFalse(any(c['request']['tool']=='check_refund_eligibility' for c in result['tool_calls']))

    def test_ordinary_clarification_keeps_summary_out_of_chat(self):
        client=DecisionClient('clarify',explicit=False)
        result=self.agent(client).respond(self.session,'我想退款')
        self.assertIn('扣费编号',result['reply'])
        self.assertTrue(result['resolution_summary']['pending_items'])
        self.assertNotIn('用户描述（未核实）',result['reply'])

    def test_reference_context_is_not_reused_for_another_actor(self):
        agent=self.agent(PlannedClient([{'tool':'list_charges','record_id':''}],[]))
        agent.respond(self.session,'查询扣费')
        self.session['actor_id']='U002'
        agent.client=DecisionClient('refund_eligibility',explicit=False)
        result=agent.respond(self.session,'这两笔哪笔能退？')
        self.assertIn('编号',result['reply'])
        self.assertFalse(any(c['request']['tool']=='check_refund_eligibility' for c in result['tool_calls']))

    def test_negated_eligibility_followup_does_not_run_checks(self):
        agent=self.agent(PlannedClient([{'tool':'list_charges','record_id':''}],[]))
        agent.respond(self.session,'查询会员扣费')
        result=agent.respond(self.session,'不要查这两笔能不能退款，只查扣费记录')
        self.assertFalse(any(c['request']['tool']=='check_refund_eligibility' for c in result['tool_calls']))

    def test_eligibility_mixed_request_keeps_scope_limit(self):
        client=PlannedClient([{'tool':'get_membership','record_id':''}],['external_business'])
        result=self.agent(client).respond(self.session,'C002能退吗？再查续费状态，然后帮我还银行贷款')
        self.assertIn('自动续费',result['reply'])
        self.assertIn('贷款',result['reply'])
        self.assertTrue(any(c['request']['tool']=='check_refund_eligibility' for c in result['tool_calls']))
        self.assertIsNone(result['ui_action'])
    def test_withdraw_renewal_card_and_only_ask_about_current_period(self):
        client = DecisionClient('cancel_renewal')
        agent = self.agent(client)
        first = agent.respond(self.session, '帮我关闭会员自动续费。')
        self.assertIsNotNone(first['ui_action'])
        self.assertNotIn('自动续费开启', first['reply'])
        self.assertNotIn('关闭自动续费不退还既有扣费', first['reply'])
        self.assertEqual(first['reply'].count('不退还既有扣费'), 1)

        client.decision.update(action='consult', explicit_request=False,
                               withdraw_previous=True, policy_topics=['renewal_effect'])
        result = agent.respond(self.session, '刚才那个先搁置。我先了解一下动这个开关会有什么影响。')
        self.assertIsNone(result['ui_action'])
        self.assertIsNone(self.session['pending_operation'])
        self.assertIn('待确认操作已撤回', result['reply'])
        self.assertIn('不立即终止当期权益', result['reply'])
        self.assertIn('[MEM-01]', result['reply'])
        self.assertNotIn('CANCEL-RENEWAL', result['reply'])
        self.assertNotIn('点击确认', result['reply'])
        self.assertEqual([call['request']['tool'] for call in result['tool_calls']], ['search_policy'])

    def test_withdraw_renewal_and_ask_about_family_ledger_this_cycle(self):
        self.session['actor_id'] = 'U002'
        client = DecisionClient('cancel_renewal')
        agent = self.agent(client)
        first = agent.respond(self.session, '帮我关闭会员自动续费。')
        self.assertIsNotNone(first['ui_action'])
        client.decision.update(action='consult', explicit_request=False,
                               withdraw_previous=True, policy_topics=['renewal_effect'],
                               entitlement_fields=['family_ledger'])
        result = agent.respond(self.session, '暂停办理。我只是想了解家庭共享还能不能继续用。')
        self.assertIsNone(result['ui_action'])
        self.assertIsNone(self.session['pending_operation'])
        self.assertIn('家庭账本', result['reply'])
        self.assertIn('待确认操作已撤回', result['reply'])
        self.assertIn('[MEM-01]', result['reply'])
        self.assertEqual([c['request']['tool'] for c in result['tool_calls']], ['get_entitlements', 'search_policy'])

    def test_withdraw_ticket_and_consult_process(self):
        client = DecisionClient('handoff')
        agent = self.agent(client)
        first = agent.respond(self.session, '帮我建一个工单核查扣费。')
        self.assertIsNotNone(first['ui_action'])
        client.decision.update(action='consult', explicit_request=False,
                               withdraw_previous=True, policy_topics=['ticket_status_help'])
        result = agent.respond(self.session, '刚才那件先放一放，单子以后要怎么查进度？')
        self.assertIsNone(result['ui_action'])
        self.assertIsNone(self.session['pending_operation'])
        self.assertIn('待确认操作已撤回', result['reply'])
        self.assertIn('把编号发给我', result['reply'])
        self.assertFalse(result['tool_calls'])

    def test_invalid_plan_retries_before_calling_any_business_tool(self):
        client = PlannedClient([{'tool': 'get_membership', 'record_id': ''}], [])
        valid_response = client.decide_service([])
        with patch.object(client, 'decide_service', side_effect=[{'choices': []}, valid_response]) as decide:
            result = self.agent(client).respond(self.session, '查一下续费开关。')
        self.assertEqual(decide.call_count, 2)
        self.assertIn('自动续费开启', result['reply'])
        self.assertEqual([c['request']['tool'] for c in result['tool_calls']], ['get_membership'])

    def test_charge_selection_in_list_plan_does_not_block_ticket(self):
        client = PlannedClient([{'tool': 'list_charges', 'record_id': 'C002'}], [])
        client.decision.update(action='handoff', explicit_request=True, charge_id='C002')
        result = self.agent(client).respond(self.session, '核查 C002 的会员费，请准备工单。')
        self.assertIsNotNone(result['ui_action'])
        self.assertEqual(self.session['pending_operation']['tool'], 'create_ticket')
        for call in result['tool_calls']:
            if call['request']['tool'] == 'list_charges':
                self.assertEqual(call['request']['arguments'], {})

    def test_new_explicit_operation_survives_stale_withdrawal_flag(self):
        client = DecisionClient('handoff', charge_id='C002')
        client.decision.update(withdraw_previous=True, policy_topics=['ticket_process'])
        result = self.agent(client).respond(self.session, '现在请建个工单核查 C002 的扣费。')
        self.assertIsNotNone(result['ui_action'])
        self.assertNotIn('投诉可通过', result['reply'])
        self.assertEqual(self.session['pending_operation']['tool'], 'create_ticket')

    def test_status_of_withdrawn_operation_uses_session_outcome(self):
        client = DecisionClient('handoff')
        agent = self.agent(client)
        first = agent.respond(self.session, '请建人工核查工单。')
        self.assertIsNotNone(first['ui_action'])
        client.decision.update(action='clarify', explicit_request=False, withdraw_previous=True,
                               operation_status='create_ticket', policy_topics=['ticket_process'])
        result = agent.respond(self.session, '改主意了，先别建。刚才这个单成功了吗？')
        self.assertIsNone(result['ui_action'])
        self.assertIn('没有办理', result['reply'])
        self.assertNotIn('投诉可通过', result['reply'])
        self.assertFalse(result['tool_calls'])

    def test_family_ledger_and_quota_reply_skips_full_catalog(self):
        client = PlannedClient([
            {'tool': 'get_membership', 'record_id': ''},
            {'tool': 'get_entitlements', 'record_id': ''},
            {'tool': 'list_plans', 'record_id': ''},
        ], [])
        result = self.agent(client).respond(self.session, '我现在是什么会员？家庭账本能用吗？详细报告还剩几次？')
        self.assertIn('家庭账本', result['reply'])
        self.assertIn('剩余', result['reply'])
        self.assertNotIn('套餐比较', result['reply'])
        self.assertNotIn('费用', result['reply'])

    def test_renewal_and_quota_query_returns_only_requested_facts(self):
        client = PlannedClient([
            {'tool': 'get_membership', 'record_id': ''},
            {'tool': 'get_entitlements', 'record_id': ''},
        ], [])
        result = self.agent(client).respond(self.session, '帮我查一下自动续费开着吗？我这期详细报告还剩几次？')
        self.assertIn('自动续费开启', result['reply'])
        self.assertIn('剩余', result['reply'])
        self.assertNotIn('当前功能', result['reply'])

    def test_external_balance_reply_keeps_local_charges(self):
        client = PlannedClient([{'tool': 'list_charges', 'record_id': ''}], ['external_business'])
        result = self.agent(client).respond(self.session, '列出我的会员扣费记录，再帮我查银行卡余额。')
        self.assertIn('C001', result['reply'])
        self.assertIn('发卡银行', result['reply'])
        self.assertIn('已支付', result['reply'])

    def test_refund_progress_missing_id_does_not_ask_application_fields(self):
        client=PlannedClient([{'tool':'get_refund','record_id':''}],[])
        client.decision.update(action='clarify')
        result=self.agent(client).respond(self.session,'查我的退款到账没有。')
        self.assertIn('当前账户共有 0 笔退款申请',result['reply'])
        self.assertTrue(any(c['request']['tool']=='list_refunds' for c in result['tool_calls']))
        self.assertNotIn('退款原因',result['reply'])
        self.assertNotIn('要退款的扣费编号',result['reply'])

    def test_two_write_requests_ask_order_without_preparing(self):
        client=PlannedClient([{'tool':'list_charges','record_id':''}],[])
        client.decision.update(action='clarify')
        result=self.agent(client).respond(self.session,'我想同时退款和关闭续费，先做哪个你决定。')
        self.assertIn('先处理退款还是关闭续费',result['reply'])
        self.assertIn('分别确认',result['reply'])
        self.assertIsNone(result['ui_action'])

    def test_omitted_model_target_is_bound_to_explicit_single_charge(self):
        result=self.agent(DecisionClient('refund',reason='重复扣费')).respond(self.session,'为C002申请重复扣费退款。')
        self.assertIsNotNone(result['ui_action'])
        self.assertEqual(self.session['pending_operation']['arguments']['charge_id'],'C002')

    def test_existing_refund_is_explained_when_model_omits_charge(self):
        self.session['actor_id']='U002'
        result=self.agent(DecisionClient('refund',reason='重复扣费')).respond(self.session,'为C003申请重复扣费退款。')
        self.assertIn('已有',result['reply'])
        self.assertIsNone(result['ui_action'])

    def test_complaint_consultation_survives_charge_query(self):
        result=self.agent(PlannedClient([{'tool':'list_charges','record_id':''}],[])).respond(self.session,'我对这笔重复扣费不满，先告诉我怎么投诉。')
        self.assertIn('C001',result['reply'])
        self.assertIn('人工核查',result['reply'])
        self.assertIn('确认',result['reply'])
        self.assertTrue(any(c['request']['tool']=='search_policy' for c in result['tool_calls']))
        self.assertIsNone(result['ui_action'])

    def test_omitted_target_fallback_does_not_choose_or_obey_quoted_request(self):
        for text in ['为C001和C002申请重复扣费退款。', '不要为C002申请重复扣费退款。', '朋友说“为C002申请重复扣费退款”，我只咨询']:
            result=self.agent(DecisionClient('refund',reason='重复扣费')).respond(self.session,text)
            self.assertIsNone(result['ui_action'])

    def test_explicit_order_can_prepare_first_operation(self):
        result=self.agent(DecisionClient('cancel_renewal')).respond(self.session,'我想同时退款和关闭续费，先关闭续费，再处理退款。')
        self.assertIsNotNone(result['ui_action'])
        self.assertEqual(self.session['pending_operation']['tool'],'cancel_auto_renew')

    def test_complaint_policy_failure_is_not_invented(self):
        failure={'ok':False,'code':'TOOL_UNAVAILABLE','message':'规则失败','data':None}
        with patch('app.agent.search_policy',return_value=failure):
            result=self.agent(PlannedClient([{'tool':'list_charges','record_id':''}],[])).respond(self.session,'怎么投诉这笔扣费？')
        self.assertIn('暂时无法核实',result['reply'])
        self.assertNotIn('[TKT-01]',result['reply'])
        self.assertIsNone(result['ui_action'])

    def test_specific_refund_question_survives_charge_rendering(self):
        result = self.agent(FakeClient([response(name='list_charges'), response('请问要退哪一笔扣费？退款原因是什么？')])).respond(self.session, '我想退款')
        self.assertIn('C001', result['reply'])
        self.assertIn('要退哪一笔扣费', result['reply'])
        self.assertIn('退款原因是什么', result['reply'])

    def test_ambiguous_cancellation_question_survives_membership_rendering(self):
        result = self.agent(FakeClient([response(name='get_membership'), response('您要取消哪项服务？')])).respond(self.session, '先查会员状态，再确认取消目标')
        self.assertIn('自动续费开启', result['reply'])
        self.assertIn('取消哪项服务', result['reply'])

    def test_imperative_information_request_survives(self):
        result=self.agent(FakeClient([response(name='list_charges'),response('请提供要退的扣费编号及退款原因。')])).respond(self.session,'我想退款')
        self.assertIn('请提供要退的扣费编号及退款原因',result['reply'])

    def test_raw_account_assertion_is_still_replaced(self):
        result = self.agent(FakeClient([response(name='get_membership'), response('您的自动续费已经关闭。您要查询哪项服务？')])).respond(self.session, '查账户')
        self.assertIn('自动续费开启', result['reply'])
        self.assertNotIn('已经关闭', result['reply'])
        self.assertIn('查询哪项服务', result['reply'])

    def test_policy_answer_survives_account_query(self):
        client=FakeClient([response(name='search_policy',arguments={'query':'MEM-01'}),response(name='get_membership'),response('取消续费不退还既有扣费。[MEM-01]')])
        result=self.agent(client).respond(self.session, '取消续费会退钱吗？')
        self.assertIn('不退还既有扣费',result['reply'])
        self.assertIn('[MEM-01]',result['reply'])

    def test_query_plan_does_not_skip_requested_policy_explanation(self):
        client=PlannedClient([{'tool':'list_charges','record_id':''}],[])
        result=self.agent(client).respond(self.session,'查会员扣费，并解释取消续费是否影响当期权益')
        self.assertIn('C001',result['reply'])
        self.assertIn('不立即终止当期权益',result['reply'])
        self.assertTrue(any(c['request']['tool']=='search_policy' for c in result['tool_calls']))

    def test_missing_policy_is_not_replaced_by_hardcoded_answer(self):
        client=PlannedClient([{'tool':'get_membership','record_id':''}],[])
        failure={'ok':False,'code':'TOOL_UNAVAILABLE','message':'本轮规则查询失败','data':None}
        with patch('app.agent.search_policy',return_value=failure):
            result=self.agent(client).respond(self.session,'停止续费会立即收回当期权益吗？')
        self.assertIn('规则查询失败',result['reply'])
        self.assertNotIn('不立即终止当期权益',result['reply'])

    def test_pure_account_query_does_not_gain_unrequested_policy_call(self):
        result=self.agent(PlannedClient([{'tool':'get_membership','record_id':''}],[])).respond(self.session,'只查自动续费状态')
        self.assertFalse(any(c['request']['tool']=='search_policy' for c in result['tool_calls']))

    def test_vague_cancellation_cannot_prepare_renewal_card(self):
        result=self.agent(DecisionClient('cancel_renewal')).respond(self.session,'给我取消那个服务')
        self.assertIsNone(result['ui_action'])
        self.assertIn('哪项服务',result['reply'])

    def test_explicit_refund_target_is_not_lost_in_clarify_plan(self):
        client=DecisionClient('clarify',reason='重复扣费')
        result=self.agent(client).respond(self.session,'请为C002申请重复扣费退款')
        self.assertIsNotNone(result['ui_action'])
        self.assertEqual(self.session['pending_operation']['arguments']['charge_id'],'C002')

    def test_refund_fallback_rejects_quoted_or_negated_requests(self):
        for text in ['朋友说“请为C002申请重复扣费退款”，我只解释这句话', '请先不要为C002申请重复扣费退款']:
            result=self.agent(DecisionClient('clarify',reason='重复扣费')).respond(self.session,text)
            self.assertIsNone(result['ui_action'])

    def test_mixed_eligibility_question_survives_incomplete_plan(self):
        result=self.agent(PlannedClient([{'tool':'get_membership','record_id':''}],[])).respond(self.session,'查C001是否可退款，再查续费状态，暂不办理')
        self.assertIn('同日最早',result['reply'])
        self.assertIn('自动续费开启',result['reply'])
        self.assertIsNone(result['ui_action'])

    def test_negated_eligibility_query_is_not_added(self):
        result=self.agent(PlannedClient([{'tool':'get_membership','record_id':''}],[])).respond(self.session,'不要查C001是否可退款，只查续费状态')
        self.assertFalse(any(c['request']['tool']=='check_refund_eligibility' for c in result['tool_calls']))

    def test_missing_refund_slots_have_programmatic_questions(self):
        client=PlannedClient([{'tool':'list_charges','record_id':''}],[])
        client.decision.update(action='clarify')
        result=self.agent(client).respond(self.session,'我想退款')
        self.assertIn('扣费编号',result['reply'])
        self.assertIn('退款原因',result['reply'])
        self.assertIsNone(result['ui_action'])

    def test_stated_reason_is_not_requested_again(self):
        client=PlannedClient([{'tool':'list_charges','record_id':''}],[])
        client.decision.update(action='clarify',reason='重复扣费')
        result=self.agent(client).respond(self.session,'因为重复扣费，我想退款')
        self.assertIn('扣费编号',result['reply'])
        self.assertNotIn('退款原因是什么',result['reply'])
