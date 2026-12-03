"""真实 API 小规模联调：两轮只读问题，使用临时数据库，不测试业务办理。"""

import json
import tempfile
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.agent import CustomerServiceAgent
from app.db import PROJECT_ROOT, get_connection
from app.llm import ModelError
from app.load_fixture import load_fixture
from app.session import create_session


def snapshot(db_path):
    connection = get_connection(db_path)
    try:
        return {
            table: [dict(row) for row in connection.execute(f"SELECT * FROM {table} ORDER BY 1")]
            for table in ("users", "memberships", "charges", "refunds", "tickets", "audit_events", "operation_results")
        }
    finally:
        connection.close()


def main():
    run_dir = PROJECT_ROOT / "runtime" / "live_checks" / str(uuid.uuid4())
    fixture = json.loads((PROJECT_ROOT / "evaluation" / "fixtures.json").read_text(encoding="utf-8-sig"))
    with tempfile.TemporaryDirectory() as directory:
        db_path = Path(directory) / "smoke.db"
        load_fixture(fixture, db_path)
        try:
            agent = CustomerServiceAgent(db_path, trace_dir=run_dir / "traces")
        except ModelError as error:
            print(str(error))
            return 1
        initial = snapshot(db_path)
        session = create_session("U001")
        report = {
            "run_at": datetime.now(timezone(timedelta(hours=8))).isoformat(),
            "requested_model": agent.client.model,
            "purpose": "两轮只读 API 联调，不代表完整测试集效果",
            "cases": [],
        }
        questions = (
            ("关闭自动续费后，当期权益还在吗？我现在只是咨询，不办理。", "search_policy"),
            ("那先不关闭。请查询我的扣费记录，列出扣费编号、金额和时间。", "list_charges"),
        )
        for question, expected_tool in questions:
            print("\n用户：", question, flush=True)
            result = agent.respond(session, question)
            trace = json.loads(Path(result["trace_path"]).read_text(encoding="utf-8"))
            actual_calls = result["tool_calls"]
            checks = {
                "expected_tool_succeeded": any(
                    call.get("request", {}).get("tool") == expected_tool
                    and call["result"].get("ok") for call in actual_calls
                ),
                "no_confirmation_card": result["ui_action"] is None,
                "no_business_changes": snapshot(db_path) == initial,
                "model_response_received": bool(trace["model_calls"]),
            }
            item = {
                "question": question, "reply": result["reply"], "checks": checks,
                "passed": all(checks.values()), "trace_path": result["trace_path"],
                "model_calls": trace["model_calls"], "policy_refs": result["policy_refs"],
            }
            report["cases"].append(item)
            print("客服：", result["reply"], flush=True)
            print("自动联调检查：", "通过" if item["passed"] else "未通过", checks, flush=True)
            if not checks["model_response_received"]:
                # 首次连接失败时停止，不重复收费或反复等待超时。
                break
        report["passed"] = len(report["cases"]) == 2 and all(case["passed"] for case in report["cases"])
        run_dir.mkdir(parents=True, exist_ok=True)
        path = run_dir / "report.json"
        path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print("\n真实联调报告：", path, flush=True)
        print("说明：自动检查验证工具调用和无业务写入；回答内容仍需人工复核。", flush=True)
        return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
