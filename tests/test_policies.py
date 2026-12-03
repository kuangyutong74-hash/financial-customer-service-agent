import json
import tempfile
import unittest
from pathlib import Path

from app.tools import search_policy


class PolicyTests(unittest.TestCase):
    def search(self, query, path=None):
        return search_policy({"request_id": "policy-test", "arguments": {"query": query}}, path)

    def test_renewal_and_benefits(self):
        result = self.search("关闭自动续费后，当期权益还在吗？")
        self.assertTrue(result["ok"])
        item = result["data"]["items"][0]
        self.assertEqual(item["policy_id"], "MEM-01")
        self.assertIn("不立即终止当期权益", item["content"])
        self.assertIsNone(result["event_id"])

    def test_refund_application_is_not_payment(self):
        items = self.search("退款申请提交了就到账了吗？")["data"]["items"]
        self.assertEqual(items[0]["policy_id"], "REF-02")

    def test_synonym(self):
        items = self.search("扣了两次，能退钱吗？")["data"]["items"]
        self.assertEqual(items[0]["policy_id"], "REF-01")

    def test_handoff(self):
        items = self.search("怎么转人工核查？")["data"]["items"]
        self.assertEqual(items[0]["policy_id"], "TKT-01")

    def test_out_of_scope(self):
        result = self.search("明天天气怎么样？")
        self.assertTrue(result["ok"])
        self.assertEqual(result["data"]["items"], [])

    def test_invalid_query(self):
        for query in (" ", None, 123):
            self.assertEqual(self.search(query)["code"], "INVALID_ARGUMENT")

    def test_missing_file(self):
        with tempfile.TemporaryDirectory() as directory:
            result = self.search("续费", Path(directory) / "missing.json")
        self.assertEqual(result["code"], "TOOL_UNAVAILABLE")
        self.assertIsNone(result["data"])

    def test_source_is_loaded_from_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "custom.json"
            policy = {"policy_id": "NEW-01", "title": "会员费用", "content": "会员费以教学配置为准。"}
            path.write_text(json.dumps([policy], ensure_ascii=False), encoding="utf-8")
            self.assertEqual(self.search("会员费多少钱", path)["data"]["items"], [policy])


if __name__ == "__main__":
    unittest.main()
