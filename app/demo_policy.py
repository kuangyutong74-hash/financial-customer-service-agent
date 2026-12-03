"""演示规则检索；只打印资料原文，不调用模型、不办理业务。"""

import argparse
import uuid

from app.tools import search_policy


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query", nargs="?", default="关闭自动续费后，当期权益还在吗？")
    args = parser.parse_args()
    result = search_policy({
        "request_id": str(uuid.uuid4()), "session_id": "policy-demo",
        "actor_id": "U001", "tool": "search_policy",
        "arguments": {"query": args.query},
        "confirmation_id": None, "idempotency_key": None,
    })
    print("问题：", args.query)
    if not result["ok"]:
        print(result["code"], result["message"])
        return
    items = result["data"]["items"]
    if not items:
        print("没有找到依据，需要澄清或人工核查，不能编造规则。")
    for item in items:
        print(f"\n[{item['policy_id']}] {item['title']}")
        print(item["content"])
    print("\n以上为检索原文；未查询账户，也未执行任何办理。")


if __name__ == "__main__":
    main()
