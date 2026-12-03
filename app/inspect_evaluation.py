"""读取成员 B 的交接材料，检查数据规模和首个测试，不修改数据库。"""

import json
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent.parent
EVALUATION_DIR = PROJECT_ROOT / "evaluation"


def read_json(filename):
    path = EVALUATION_DIR / filename
    with path.open("r", encoding="utf-8-sig") as file:
        return json.load(file)


def main():
    fixture = read_json("fixtures.json")

    print("=== 模拟数据规模 ===")
    for table in ("users", "memberships", "charges", "refunds", "tickets"):
        print(f"{table}: {len(fixture[table])} 条")

    print("\n=== U001 的扣费记录 ===")
    for charge in fixture["charges"]:
        if charge["user_id"] == "U001":
            print(
                charge["charge_id"],
                f"{charge['amount_fen'] / 100:.2f}",
                "元",
                charge["charged_at"],
                charge["status"],
            )

    cases = []
    path = EVALUATION_DIR / "business_dev.jsonl"
    with path.open("r", encoding="utf-8-sig") as file:
        for line in file:
            if line.strip():
                cases.append(json.loads(line))

    print(f"\n开发测试用例：{len(cases)} 个")
    first_case = cases[0]
    print("\n=== 第一个测试 ===")
    print("编号：", first_case["case_id"])
    print("目标：", first_case["description"])

    for number, step in enumerate(first_case["steps"], start=1):
        print(f"步骤 {number}:", step["action"], step["payload"])

    print("\n预期数据库状态：")
    for assertion in first_case["expected"]["state_assertions"]:
        print(assertion)


if __name__ == "__main__":
    main()
