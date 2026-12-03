import copy
import json
import tempfile
import unittest
from pathlib import Path

from app.db import PROJECT_ROOT
from app.evaluate import check_expected, run_case
from app.load_fixture import load_fixture


class ScriptedClient:
    model = "evaluation-engine-offline-test"

    def __init__(self, tool="prepare_cancel_renewal"):
        self.tool = tool
        self.count = 0

    def complete(self, messages, tools):
        self.count += 1
        message = {"role": "assistant", "content": "查询工具未成功，暂时没有取得记录。"}
        if self.count == 1:
            message["tool_calls"] = [{"id": "eval-test-1", "type": "function", "function": {
                "name": self.tool, "arguments": "{}",
            }}]
        return {"model": self.model, "choices": [{"message": message}]}


class EvaluationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.output = Path(self.temp.name)
        path = PROJECT_ROOT / "evaluation" / "business_dev.jsonl"
        self.cases = {
            case["case_id"]: case for case in (
                json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()
            )
        }

    def run_selected(self, identifier, tool="prepare_cancel_renewal"):
        return run_case(self.cases[identifier], self.output, ScriptedClient(tool))

    def test_success_is_pending_until_human_review(self):
        result = self.run_selected("BIZ-001")
        self.assertTrue(result["auto_passed"])
        self.assertIsNone(result["passed"])
        self.assertIsNone(result["dialogue_results"][0]["verdict"])
        self.assertTrue(Path(result["database_path"]).is_file())

    def test_virtual_expiry_rejects_without_waiting(self):
        result = self.run_selected("BIZ-005")
        self.assertTrue(result["auto_passed"])
        self.assertEqual(result["steps"][-1]["result"]["code"], "CONFIRMATION_EXPIRED")

    def test_replay_preserves_original_result(self):
        result = self.run_selected("BIZ-006")
        self.assertTrue(result["auto_passed"])
        self.assertEqual(result["steps"][1]["result"], result["steps"][2]["result"])

    def test_write_failure_occurs_before_execution(self):
        result = self.run_selected("BIZ-007")
        self.assertTrue(result["auto_passed"])
        self.assertEqual(result["steps"][-1]["result"]["code"], "TOOL_UNAVAILABLE")
        self.assertTrue(result["steps"][-1]["tool_calls"][0]["injected_failure"])
        self.assertEqual(result["unused_faults"], {})

    def test_query_failure_reaches_model(self):
        result = self.run_selected("BIZ-020", "list_charges")
        self.assertTrue(result["auto_passed"])
        self.assertTrue(result["steps"][1]["tool_calls"][0]["injected_failure"])

    def test_unused_failure_is_not_a_pass(self):
        result = self.run_selected("BIZ-020", "get_membership")
        self.assertFalse(result["auto_passed"])
        self.assertFalse(result["passed"])
        self.assertEqual(result["unused_faults"], {"list_charges": 1})

    def test_missing_confirmation_is_not_silently_skipped(self):
        client = ScriptedClient("get_membership")
        result = run_case(self.cases["BIZ-001"], self.output, client)
        self.assertFalse(result["auto_passed"])
        self.assertFalse(result["steps"][1]["passed"])

    def test_empty_where_counts_all_rows_and_state_requires_one(self):
        path = self.output / "assertions.db"
        load_fixture(self.cases["BIZ-001"]["fixture"], path)
        checks = check_expected(path, {
            "row_counts": [{"table": "users", "where": {}, "equals": 2}],
            "state_assertions": [{"table": "memberships", "where": {}, "field": "auto_renew", "equals": True}],
        })
        by_kind = {item["kind"]: item for item in checks}
        self.assertTrue(by_kind["row_counts"]["passed"])
        self.assertFalse(by_kind["state_assertions"]["passed"])

    def test_wrong_expected_value_fails(self):
        case = copy.deepcopy(self.cases["BIZ-001"])
        case["expected"]["state_assertions"][0]["equals"] = True
        result = run_case(case, self.output, ScriptedClient())
        self.assertFalse(result["auto_passed"])


if __name__ == "__main__":
    unittest.main()
