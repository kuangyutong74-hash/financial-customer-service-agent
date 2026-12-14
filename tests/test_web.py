import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from app import web_support
from app.agent import CustomerServiceAgent
from app.db import PROJECT_ROOT, get_connection
from app.llm import ModelError
from test_service_decisions import DecisionClient


class FakeClient:
    model = "web-offline-test"

    def __init__(self, tool=None):
        self.tool = tool

    def complete(self, messages, tools):
        message = {"role": "assistant", "content": "当期权益仍有效，这只是咨询。"}
        if self.tool:
            message["tool_calls"] = [{"id": "web-test-call", "type": "function", "function": {
                "name": self.tool, "arguments": "{}",
            }}]
        return {"model": self.model, "choices": [{"message": message}]}


class WebTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.db = self.root / "web.db"
        self.client = FakeClient()
        self.path_patch = patch.object(web_support, "DEFAULT_WEB_DB", self.db)
        self.path_patch.start()
        self.addCleanup(self.path_patch.stop)
        self.factory_patch = patch.object(
            web_support, "create_web_agent",
            side_effect=lambda db: CustomerServiceAgent(db, self.client, self.root / "traces"),
        )
        self.factory_patch.start()
        self.addCleanup(self.factory_patch.stop)
        self.app = AppTest.from_file(str(PROJECT_ROOT / "app" / "web.py"), default_timeout=15)

    def start(self):
        self.app.run()
        self.assertEqual(len(self.app.exception), 0)

    def scalar(self, sql):
        connection = get_connection(self.db)
        try:
            return connection.execute(sql).fetchone()[0]
        finally:
            connection.close()

    def prepare(self):
        self.client.tool = "prepare_cancel_renewal"
        self.app.chat_input[0].set_value("帮我关闭自动续费").run()
        self.assertEqual(len(self.app.exception), 0)
        self.assertIsNotNone(self.app.session_state["service_session"]["pending_operation"])

    def test_initial_page_and_consultation(self):
        self.start()
        self.assertIn("把问题说清", self.app.title[0].value)
        self.assertEqual(self.app.metric[0].value, "已开启")
        self.app.chat_input[0].set_value("只是咨询权益是否继续有效").run()
        self.assertEqual(len(self.app.exception), 0)
        self.assertIsNone(self.app.session_state["service_session"]["pending_operation"])
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM audit_events"), 0)

    def test_boundary_users_are_available_and_can_be_selected(self):
        self.start()
        for uid in ('U101','U104'):
            self.app.selectbox(key='actor_selector').select(uid).run()
            self.assertEqual(len(self.app.exception),0)
            self.assertEqual(uid,self.app.session_state['service_session']['actor_id'])
            self.assertFalse(self.app.chat_input[0].disabled)

    def test_repeated_new_conversations_can_send_and_answer(self):
        self.start()
        previous=None
        for index in range(3):
            self.app.button(key='new_conversation').click().run()
            self.assertEqual(len(self.app.exception),0)
            current=self.app.session_state['service_session']['session_id']
            self.assertNotEqual(previous,current)
            self.assertEqual([],self.app.session_state['turns'])
            self.assertFalse(self.app.chat_input[0].disabled)
            self.app.chat_input[0].set_value('咨询权益'+str(index)).run()
            self.assertEqual(len(self.app.exception),0)
            self.assertEqual(2,len(self.app.session_state['turns']))
            self.assertEqual('咨询权益'+str(index),self.app.session_state['turns'][0]['content'])
            self.assertEqual(current,self.app.session_state['service_session']['session_id'])
            previous=current

    def reload_browser(self, params=None):
        app = AppTest.from_file(str(PROJECT_ROOT / 'app/web.py'), default_timeout=15)
        app.query_params.update(params if params is not None else dict(self.app.query_params))
        app.run()
        self.assertEqual(len(app.exception), 0)
        return app

    def test_browser_refresh_restores_dialogue_and_same_session(self):
        self.start()
        self.app.chat_input[0].set_value('只是咨询当期权益').run()
        turns=copy.deepcopy(self.app.session_state['turns'])
        session_id=self.app.session_state['service_session']['session_id']
        refreshed=self.reload_browser()
        self.assertEqual(refreshed.session_state['turns'],turns)
        self.assertEqual(refreshed.session_state['service_session']['session_id'],session_id)
        self.assertEqual(self.scalar('SELECT COUNT(*) FROM audit_events'),0)

    def test_refresh_preserves_valid_confirmation_without_extending_it(self):
        self.start();self.prepare()
        pending=copy.deepcopy(self.app.session_state['service_session']['pending_operation'])
        refreshed=self.reload_browser()
        self.assertEqual(refreshed.session_state['service_session']['pending_operation'],pending)
        refreshed.button(key='confirm_operation').click().run()
        self.assertEqual(self.scalar('SELECT COUNT(*) FROM audit_events'),1)
        self.assertIsNone(refreshed.session_state['service_session']['pending_operation'])

    def test_expired_confirmation_is_not_revived_by_refresh(self):
        self.start();self.prepare()
        connection=get_connection(self.db)
        try:
            with connection:
                connection.execute("UPDATE confirmations SET expires_at='2000-01-01T00:00:00+08:00'")
        finally:connection.close()
        refreshed=self.reload_browser()
        self.assertIsNone(refreshed.session_state['service_session']['pending_operation'])
        self.assertFalse(any(b.key=='confirm_operation' for b in refreshed.button))
        self.assertEqual(self.scalar('SELECT COUNT(*) FROM audit_events'),0)

    def test_other_workspace_cannot_restore_conversation(self):
        from app.chat_history import new_workspace
        self.start()
        self.app.chat_input[0].set_value('仅本浏览器的聊天').run()
        params=dict(self.app.query_params);params['workspace']=new_workspace()
        refreshed=self.reload_browser(params)
        self.assertEqual(refreshed.session_state['turns'],[])

    def test_history_switch_can_return_to_both_conversations(self):
        self.start()
        self.app.chat_input[0].set_value('第一段查询').run()
        first_id=self.app.session_state['service_session']['session_id']
        self.app.button(key='new_conversation').click().run()
        self.app.chat_input[0].set_value('第二段查询').run()
        second_id=self.app.session_state['service_session']['session_id']
        self.app.selectbox(key='history_selector_U001_'+second_id).select(first_id).run()
        self.assertEqual(self.app.session_state['service_session']['session_id'],first_id)
        self.app.selectbox(key='history_selector_U001_'+first_id).select(second_id).run()
        self.assertEqual(self.app.session_state['service_session']['session_id'],second_id)
        self.assertEqual(len(self.app.exception),0)
    def test_ticket_card_renders_topic_once_without_internal_data(self):
        self.start()
        self.client = DecisionClient('handoff', charge_id='C002')
        self.app.chat_input[0].set_value('请建工单核查 C002 的会员扣费').run()
        self.assertEqual(len(self.app.exception), 0)
        turn = self.app.session_state["turns"][-1]["content"]
        self.assertEqual(turn, '请核对下方卡片，再决定是否办理。')
        texts = "\n".join(node.value for node in self.app.markdown)
        self.assertEqual(texts.count('会员扣费核查：请建工单核查 C002 的会员扣费'), 1)
        self.assertNotIn('amount_fen', texts)
        self.assertNotIn('类别：billing', texts)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM audit_events"), 0)

    def test_confirm_changes_database_and_account_panel(self):
        self.start()
        self.prepare()
        self.assertEqual(self.scalar("SELECT auto_renew FROM memberships WHERE membership_id='M001'"), 1)
        self.app.button(key="confirm_operation").click().run()
        self.assertEqual(len(self.app.exception), 0)
        self.assertEqual(self.app.metric[0].value, "已关闭")
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM audit_events"), 1)
        self.assertIsNone(self.app.session_state["service_session"]["pending_operation"])
        self.app.run()
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM audit_events"), 1)

    def test_cancel_has_no_business_write(self):
        self.start()
        self.prepare()
        self.app.button(key="cancel_operation").click().run()
        self.assertEqual(len(self.app.exception), 0)
        self.assertEqual(self.app.metric[0].value, "已开启")
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM audit_events"), 0)

    def test_user_switch_cancels_old_card_and_isolates_history(self):
        self.start()
        self.prepare()
        old_session = copy.deepcopy(self.app.session_state["service_session"])
        self.app.selectbox(key="actor_selector").select("U002").run()
        self.assertEqual(len(self.app.exception), 0)
        session = self.app.session_state["service_session"]
        self.assertEqual(session["actor_id"], "U002")
        self.assertNotEqual(session["session_id"], old_session["session_id"])
        self.assertEqual(self.app.session_state["turns"], [])
        self.assertIsNone(session["pending_operation"])
        self.assertEqual(self.scalar("SELECT status FROM confirmations"), "cancelled")
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM audit_events"), 0)

    def test_missing_key_has_readable_error(self):
        with patch.object(web_support, "create_web_agent", side_effect=ModelError("尚未配置 DEEPSEEK_API_KEY")):
            self.start()
        self.assertIn("DEEPSEEK_API_KEY", self.app.error[0].value)

    def test_runtime_failure_displays_handoff_summary_without_writing_ticket(self):
        self.start()
        with patch.object(self.client, 'complete', side_effect=ModelError('模型网络请求失败')):
            self.app.chat_input[0].set_value('我之前说的扣费问题还没有解决').run()
        self.assertEqual(len(self.app.exception), 0)
        self.assertIn('处理与交接摘要', [item.label for item in self.app.expander])
        summary = self.app.session_state['service_session']['resolution_summary']
        self.assertTrue(summary['known_facts'])
        self.assertTrue(summary['pending_items'])
        self.assertEqual(self.scalar('SELECT COUNT(*) FROM tickets'), 0)


if __name__ == "__main__":
    unittest.main()
