"""复现明确办理被重复追问、文本虚构卡片的问题。"""

import json
import tempfile
import unittest
from pathlib import Path

from app.agent import CustomerServiceAgent
from app.db import PROJECT_ROOT, get_connection
from app.load_fixture import load_fixture
from app.session import create_session


class DecisionClient:
    model = "offline-decision-test"

    def __init__(self, action, charge_id="", reason="", explicit=True):
        self.decision = {"action": action, "charge_id": charge_id,
                         "reason": reason, "explicit_request": explicit}

    def decide_service(self, messages):
        return {"model": self.model, "choices": [{"message": {
            "role": "assistant", "content": None,
            "tool_calls": [{"id": "route-test", "type": "function", "function": {
                "name": "select_service_action", "arguments": json.dumps(self.decision),
            }}],
        }}]}

    def complete(self, messages, tools):
        return {"model": self.model, "choices": [{"message": {
            "role": "assistant", "content": "需要我再为您准备确认卡片吗？",
        }}]}


class ServiceDecisionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.db = self.root / "business.db"
        fixture = json.loads((PROJECT_ROOT / "evaluation" / "fixtures.json").read_text(encoding="utf-8-sig"))
        load_fixture(fixture, self.db)
        self.session = create_session("U001")

    def agent(self, client):
        return CustomerServiceAgent(self.db, client, self.root / "traces")

    def test_explicit_cancel_prepares_without_second_question(self):
        result = self.agent(DecisionClient("cancel_renewal")).respond(self.session, "请关闭我的自动续费")
        self.assertIsNotNone(result["ui_action"])
        self.assertEqual(self.session["pending_operation"]["tool"], "cancel_auto_renew")

    def test_explicit_ticket_uses_existing_target_without_extra_question(self):
        result = self.agent(DecisionClient("handoff", "C002")).respond(self.session, "请建工单核查 C002")
        self.assertIsNotNone(result["ui_action"])
        self.assertIn("C002", self.session["handoff"]["reason"])

    def test_explicit_refund_does_not_reask_stated_reason(self):
        result = self.agent(DecisionClient("refund", "C002", "重复扣费")).respond(self.session, "请对 C002 申请重复扣费退款")
        self.assertIsNotNone(result["ui_action"])

    def test_consultation_does_not_prepare(self):
        result = self.agent(DecisionClient("consult", explicit=False)).respond(self.session, "只问取消规则，不要办理")
        self.assertIsNone(result["ui_action"])

    def test_intent_change_replaces_old_confirmation(self):
        agent = self.agent(DecisionClient("refund", "C002", "重复扣费"))
        first = agent.respond(self.session, "给 C002 申请重复扣费退款")
        self.assertIsNotNone(first["ui_action"])
        old_id = first["ui_action"]["confirmation_id"]
        agent.client = DecisionClient("cancel_renewal")
        second = agent.respond(self.session, "先不退款，改为关闭续费")
        self.assertIsNotNone(second["ui_action"])
        self.assertEqual(self.session["pending_operation"]["tool"], "cancel_auto_renew")
        connection = get_connection(self.db)
        try:
            self.assertEqual(connection.execute("SELECT status FROM confirmations WHERE confirmation_id=?", (old_id,)).fetchone()[0], "cancelled")
        finally:
            connection.close()

    def test_no_real_card_means_no_claim_of_card(self):
        class ClaimClient:
            model = "offline-claim-test"
            def complete(self, messages, tools):
                return {"choices": [{"message": {"role": "assistant", "content": "我已为您准备关闭续费的确认卡片，请点击确认按钮。"}}]}
        result = self.agent(ClaimClient()).respond(self.session, "帮我关闭续费")
        self.assertIsNone(result["ui_action"])
        self.assertIn("尚未生成", result["reply"])
        self.assertNotIn("我已为您准备", result["reply"])


if __name__ == "__main__":
    unittest.main()
