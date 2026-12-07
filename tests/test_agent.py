import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.agent import CustomerServiceAgent, TOOL_SCHEMAS
from app.db import PROJECT_ROOT, get_connection
from app.llm import DeepSeekClient, ModelError
from app.load_fixture import load_fixture
from app.session import create_session


def response(content=None, name=None, arguments=None):
    message = {"role": "assistant", "content": content}
    if name:
        message["tool_calls"] = [{"id": "call-1", "type": "function", "function": {
            "name": name, "arguments": json.dumps(arguments if arguments is not None else {}),
        }}]
    return {"model": "offline-test-model", "usage": {"total_tokens": 10},
            "choices": [{"message": message}]}


class FakeClient:
    model = "offline-test-request"

    def __init__(self, responses):
        self.responses = iter(responses)
        self.requests = []

    def complete(self, messages, tools):
        self.requests.append(copy.deepcopy(messages))
        item = next(self.responses)
        if isinstance(item, Exception):
            raise item
        return item


class AgentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.db = self.root / "test.db"
        fixture = json.loads((PROJECT_ROOT / "evaluation" / "fixtures.json").read_text(encoding="utf-8-sig"))
        load_fixture(fixture, self.db)
        self.session = create_session("U001")

    def agent(self, responses):
        return CustomerServiceAgent(self.db, FakeClient(responses), self.root / "traces")

    def value(self, sql):
        connection = get_connection(self.db)
        try:
            return connection.execute(sql).fetchone()[0]
        finally:
            connection.close()

    def test_rule_search_and_model_metadata(self):
        agent = self.agent([
            response(name="search_policy", arguments={"query": "关闭续费影响权益吗"}),
            response("当期权益仍有效。[MEM-01]"),
        ])
        result = agent.respond(self.session, "关闭续费影响权益吗？")
        self.assertIn("MEM-01", result["policy_refs"])
        self.assertEqual(result["tool_calls"][0]["request"]["actor_id"], "U001")
        trace = json.loads(Path(result["trace_path"]).read_text(encoding="utf-8"))
        self.assertEqual(trace["model_calls"][0]["returned_model"], "offline-test-model")
        self.assertEqual(self.value("SELECT COUNT(*) FROM audit_events"), 0)

    def test_prepare_then_explicit_confirmation(self):
        agent = self.agent([response(name="prepare_cancel_renewal")])
        result = agent.respond(self.session, "关闭自动续费")
        self.assertIsNotNone(result["ui_action"])
        self.assertEqual(self.value("SELECT auto_renew FROM memberships WHERE membership_id='M001'"), 1)
        confirmed = agent.confirm(self.session, result["ui_action"]["confirmation_id"])
        self.assertIn("已关闭", confirmed["reply"])
        self.assertEqual(self.value("SELECT COUNT(*) FROM audit_events"), 1)

    def test_cancel_reports_actual_renewal_without_write(self):
        agent = self.agent([response(name='prepare_cancel_renewal')])
        prepared = agent.respond(self.session, '关闭自动续费')
        result = agent.cancel(self.session, prepared['ui_action']['confirmation_id'])
        self.assertIn('仍开启', result['reply'])
        self.assertIsNone(self.session['pending_operation'])
        self.assertEqual(self.value('SELECT COUNT(*) FROM audit_events'), 0)

    def test_quota_boundary_cannot_be_rewritten_as_guaranteed_renewal(self):
        agent = self.agent([response(name='get_entitlements'), response('到期将自动重置额度。')])
        result = agent.respond(self.session, '查权益')
        self.assertNotIn('将自动重置', result['reply'])
        self.assertIn('只有存在新的有效会员周期', result['reply'])
        self.assertEqual(self.value('SELECT COUNT(*) FROM audit_events'), 0)

    def test_new_message_invalidates_previous_card(self):
        agent = self.agent([response(name="prepare_cancel_renewal"), response("好的，只查询，不办理。")])
        first = agent.respond(self.session, "关闭续费")
        old_id = first["ui_action"]["confirmation_id"]
        agent.respond(self.session, "先别办，只问问")
        self.assertIsNone(self.session["pending_operation"])
        agent.confirm(self.session, old_id)
        self.assertEqual(self.value("SELECT COUNT(*) FROM audit_events"), 0)

    def test_model_cannot_call_actual_write_tool(self):
        agent = self.agent([response(name="submit_refund", arguments={"charge_id": "C002", "reason": "重复"})])
        result = agent.respond(self.session, "退款")
        self.assertIn("未开放", result["reply"])
        self.assertEqual(result["tool_calls"], [])
        self.assertEqual(self.value("SELECT COUNT(*) FROM audit_events"), 0)

    def test_model_cannot_inject_identity(self):
        agent = self.agent([response(name="get_refund", arguments={"refund_id": "R002", "actor_id": "U002"})])
        result = agent.respond(self.session, "查退款")
        self.assertIn("不符合接口", result["reply"])
        self.assertEqual(result["tool_calls"], [])

    def test_cross_user_query_is_rejected(self):
        agent = self.agent([
            response(name="get_refund", arguments={"refund_id": "R002"}), response("未找到当前用户的记录。"),
        ])
        result = agent.respond(self.session, "查 R002")
        self.assertEqual(result["tool_calls"][0]["result"]["code"], "NOT_FOUND")
        self.assertIsNone(self.session["known_facts"]["refund_id"])

    def test_refund_preparation_is_not_execution(self):
        agent = self.agent([response(name="prepare_refund", arguments={"charge_id": "C002", "reason": "重复扣费"})])
        result = agent.respond(self.session, "申请 C002 退款")
        self.assertIsNotNone(result["ui_action"])
        self.assertEqual(self.value("SELECT COUNT(*) FROM refunds"), 1)
        self.assertEqual(self.value("SELECT COUNT(*) FROM audit_events"), 0)

    def test_history_contains_tool_evidence(self):
        agent = self.agent([response(name="list_charges"), response("有两笔扣费。"), response("每笔29元。")])
        agent.respond(self.session, "查扣费")
        agent.respond(self.session, "每笔多少")
        history = agent.client.requests[-1]
        self.assertTrue(any(item["role"] == "tool" and "C002" in item["content"] for item in history))

    def test_model_failure_is_reported(self):
        agent = self.agent([ModelError("模型网络请求失败或超时")])
        result = agent.respond(self.session, "查询")
        self.assertIn("失败", result["reply"])
        self.assertEqual(self.value("SELECT COUNT(*) FROM audit_events"), 0)

    def test_round_budget(self):
        agent = self.agent([response(name="get_membership") for _ in range(4)])
        result = agent.respond(self.session, "查询")
        self.assertEqual(len(agent.client.requests), 4)
        self.assertIn("预算", result["reply"])

    def test_real_write_functions_are_absent_from_catalog(self):
        names = {schema["function"]["name"] for schema in TOOL_SCHEMAS}
        self.assertTrue(names.isdisjoint({"submit_refund", "cancel_auto_renew", "create_ticket", "confirm_operation"}))

    def test_no_key_means_no_request(self):
        with patch.dict("os.environ", {"DEEPSEEK_API_KEY": ""}):
            with self.assertRaises(ModelError):
                DeepSeekClient()


if __name__ == "__main__":
    unittest.main()
