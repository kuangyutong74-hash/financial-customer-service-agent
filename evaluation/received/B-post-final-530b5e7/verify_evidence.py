import json
from pathlib import Path
from app.evaluate import check_expected, digest

def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))

def rows(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines()]

dataset = Path("evaluation/business_final.jsonl")
cases = {r["case_id"]:r for r in rows(dataset)}
for label, expected_count in (("定向", 3), ("全量", 28)):
    scored = rows(Path(f"{label}评分.jsonl"))
    assert len(scored) == len({r["case_id"] for r in scored}) == expected_count
    for item in scored:
        path = Path(item["result_path"])
        result = read(path)
        manifest = read(path.parent.parent / "manifest.json")
        assert manifest["dataset_sha256"] == digest(dataset)
        case = cases[item["case_id"]]
        assert result["case_id"] == item["case_id"]
        assert [step["input"] for step in result["steps"]] == case["steps"]
        assertions = check_expected(path.parent / "business.db", case["expected"])
        assert assertions == result["assertion_results"]
        assert result["auto_passed"] == (all(r["passed"] for r in assertions) and all(s["passed"] for s in result["steps"]) and not result["unused_faults"])
        for step in result["steps"]:
            if step.get("trace_path"):
                name = step["trace_path"].replace(chr(92), "/").split("/")[-1]
                read(path.parent / "traces" / name)
    print(label, expected_count, "verified")
