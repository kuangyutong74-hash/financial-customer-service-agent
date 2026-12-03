"""本地模型联调入口，后续网页复用同一个 Agent。"""

import argparse

from app.agent import CustomerServiceAgent
from app.db import PROJECT_ROOT
from app.llm import ModelError
from app.session import cancel_pending, create_session


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--actor", choices=["U001", "U002"], default="U001")
    args = parser.parse_args()
    db_path = PROJECT_ROOT / "runtime" / "integration.db"
    if not db_path.is_file():
        parser.exit(1, "请先运行 python -m app.load_fixture 创建联调数据库。\n")
    try:
        agent = CustomerServiceAgent(db_path)
    except ModelError as error:
        parser.exit(1, str(error) + "\n")
    session = create_session(args.actor)
    print("模拟用户：", args.actor)
    print("输入 /confirm 模拟确认按钮，/cancel 取消，/exit 退出；普通文本不会直接执行写操作。")
    try:
        while True:
            text = input("\n你：").strip()
            if text == "/exit":
                break
            if text == "/cancel":
                cancel_pending(session, db_path)
                session["messages"].append({"role": "user", "content": "[程序事件] 用户取消待确认办理。"})
                print("已取消待确认操作。")
                continue
            if not text:
                continue
            if text == "/confirm":
                pending = session["pending_operation"]
                if pending is None:
                    print("当前没有待确认操作。")
                    continue
                result = agent.confirm(session, pending["confirmation_id"])
            else:
                result = agent.respond(session, text)
            print("客服：", result["reply"])
            if result["policy_refs"]:
                print("本轮检索依据：", ", ".join(result["policy_refs"]))
            if result["ui_action"]:
                print("待确认：", result["ui_action"]["summary"])
                print("请输入 /confirm 或 /cancel。")
            print("运行日志：", result["trace_path"])
    except (EOFError, KeyboardInterrupt):
        print("\n结束联调。")
    finally:
        cancel_pending(session, db_path)


if __name__ == "__main__":
    main()
