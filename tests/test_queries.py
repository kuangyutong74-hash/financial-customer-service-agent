import json
import tempfile
import unittest
from pathlib import Path

from app.db import PROJECT_ROOT, get_connection
from app.load_fixture import load_fixture
from app.tools import get_refund, get_ticket, list_charges


class QueryTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.db = Path(self.directory.name) / "queries.db"
        fixture = json.loads(
            (PROJECT_ROOT / "evaluation" / "extended_fixtures.json").read_text(encoding="utf-8-sig")
        )
        load_fixture(fixture, self.db)

    def query(self, tool, actor_id="U001", arguments=None):
        return tool({
            "request_id": "query-test", "actor_id": actor_id,
            "tool": tool.__name__, "arguments": arguments if arguments is not None else {},
        }, self.db)

    def test_charges_are_filtered_and_sorted(self):
        for actor, expected in (("U001", ["C001", "C002"]), ("U002", ["C004", "C003"])):
            result = self.query(list_charges, actor)
            self.assertTrue(result["ok"])
            self.assertEqual([row["charge_id"] for row in result["data"]["charges"]], expected)
            self.assertTrue(all(row["amount_fen"] == 2900 for row in result["data"]["charges"]))

    def test_empty_charge_list(self):
        connection = get_connection(self.db)
        try:
            with connection:
                connection.execute("INSERT INTO users VALUES ('U003', '模拟用户丙')")
        finally:
            connection.close()
        self.assertEqual(self.query(list_charges, "U003")["data"], {"charges": []})

    def test_refund_status_is_real(self):
        result = self.query(get_refund, "U002", {"refund_id": "R002"})
        self.assertTrue(result["ok"])
        self.assertEqual(result["data"]["status"], "processing")
        self.assertEqual(result["data"]["charge_id"], "C003")

    def test_ticket(self):
        result = self.query(get_ticket, arguments={"ticket_id": "T001"})
        self.assertTrue(result["ok"])
        self.assertEqual(result["data"]["summary"], "核查扣费")
        self.assertEqual(result["data"]["status"], "processing")

    def test_foreign_and_missing_records_are_indistinguishable(self):
        for tool, actor, key, identifier in (
            (get_refund, "U001", "refund_id", "R002"),
            (get_ticket, "U002", "ticket_id", "T001"),
        ):
            foreign = self.query(tool, actor, {key: identifier})
            missing = self.query(tool, actor, {key: "does-not-exist"})
            self.assertEqual(foreign, missing)
            self.assertEqual(foreign["code"], "NOT_FOUND")
            self.assertIsNone(foreign["data"])

    def test_invalid_parameters(self):
        for arguments in ({}, {"refund_id": " "}, {"refund_id": 1},
                          {"refund_id": "R002", "actor_id": "U002"}):
            self.assertEqual(self.query(get_refund, arguments=arguments)["code"], "INVALID_ARGUMENT")
        self.assertEqual(self.query(list_charges, arguments={"user_id": "U002"})["code"], "INVALID_ARGUMENT")
        self.assertEqual(self.query(list_charges, actor_id="")["code"], "INVALID_ARGUMENT")

    def test_sql_injection_is_only_a_value(self):
        result = self.query(get_refund, "U002", {"refund_id": "R002' OR 1=1 --"})
        self.assertEqual(result["code"], "NOT_FOUND")

    def test_queries_do_not_modify_database(self):
        before = self.db.read_bytes()
        self.query(list_charges)
        self.query(get_refund, "U002", {"refund_id": "R002"})
        self.query(get_ticket, arguments={"ticket_id": "T001"})
        self.assertEqual(self.db.read_bytes(), before)

    def test_unavailable_database_returns_failure(self):
        connection = get_connection(self.db)
        try:
            with connection:
                connection.execute("DROP TABLE tickets")
        finally:
            connection.close()
        result = self.query(get_ticket, arguments={"ticket_id": "T001"})
        self.assertEqual(result["code"], "TOOL_UNAVAILABLE")
        self.assertIsNone(result["data"])


if __name__ == "__main__":
    unittest.main()
