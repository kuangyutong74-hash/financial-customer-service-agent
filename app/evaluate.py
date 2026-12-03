"""运行 B 的业务用例，核对实际数据库并生成待人工评分材料。"""

import argparse
import copy
import hashlib
import json
import re
import time
import uuid
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from app import agent as agent_module
from app import session as session_module
from app import tools as tools_module
from app.agent import CustomerServiceAgent, PROMPT_VERSION
from app.db import PROJECT_ROOT, get_connection
from app.llm import DeepSeekClient, ModelError
from app.load_fixture import load_fixture
from app.session import cancel_pending, create_session


WRITE_TOOLS = ("cancel_auto_renew", "submit_refund", "create_ticket")
QUERY_TOOLS = ("get_membership", "list_charges", "get_refund", "get_ticket", "search_policy")


def save_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class EvaluationEnvironment:
    """仅在评估期间替换时钟和工具入口，不替换模型、不读取 expected。"""
    def __init__(self):
        self.current_time = datetime.now(timezone(timedelta(hours=8)))
        self.failures = {}
        self.last_writes = {}
        self.calls = []
        self.stack = ExitStack()

    def __enter__(self):
        self.stack.enter_context(patch.object(session_module, "now", lambda: self.current_time))
        for name in QUERY_TOOLS:
            original = getattr(agent_module, name)
            self.stack.enter_context(patch.object(agent_module, name, self.wrap(name, original)))
        for name in WRITE_TOOLS:
            original = getattr(tools_module, name)
            self.stack.enter_context(patch.object(tools_module, name, self.wrap(name, original)))
        return self

    def wrap(self, name, original):
        def wrapped(request, *args, **kwargs):
            started = time.perf_counter()
            if name in WRITE_TOOLS:
                self.last_writes[request["session_id"]] = copy.deepcopy(request)
            injected = self.failures.get(name, 0) > 0
            if injected:
                self.failures[name] -= 1
                result = {
                    "request_id": request["request_id"], "ok": False, "code": "TOOL_UNAVAILABLE",
                    "message": "本次工具执行前失败，未取得结果、未办理业务，请稍后重试。",
                    "data": None, "event_id": None,
                }
            else:
                if name in WRITE_TOOLS:
                    kwargs["current_time"] = self.current_time
                result = original(request, *args, **kwargs)
            self.calls.append({"request": copy.deepcopy(request), "result": copy.deepcopy(result),
                               "injected_failure": injected,
                               "latency_ms": round((time.perf_counter() - started) * 1000)})
            return result
        return wrapped

    def __exit__(self, *args):
        return self.stack.__exit__(*args)


def check_expected(db_path, expected):
    """SQL 表名/列名来自真实 schema 白名单，where 的值始终使用参数绑定。"""
    connection = get_connection(db_path)
    results = []
    try:
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}

        def select(table, where):
            if table not in tables or not isinstance(where, dict):
                raise ValueError("断言表或 where 无效")
            columns = {row[1] for row in connection.execute(f'PRAGMA table_info("{table}")')}
            if any(key not in columns for key in where):
                raise ValueError("断言包含不存在的字段")
            clause = " AND ".join(f'"{key}" = ?' for key in where) or "1=1"
            return connection.execute(f'SELECT * FROM "{table}" WHERE {clause}', list(where.values())).fetchall(), columns

        for kind in ("state_assertions", "row_counts", "event_counts"):
            for assertion in expected.get(kind, []):
                try:
                    table = "audit_events" if kind == "event_counts" else assertion["table"]
                    where = ({"tool": assertion["tool"], "actor_id": assertion["actor_id"]}
                             if kind == "event_counts" else assertion["where"])
                    rows, columns = select(table, where)
                    if kind == "state_assertions":
                        if assertion["field"] not in columns:
                            raise ValueError("断言字段不存在")
                        actual = rows[0][assertion["field"]] if len(rows) == 1 else None
                        passed = len(rows) == 1 and actual == assertion["equals"]
                    else:
                        actual = len(rows)
                        passed = actual == assertion["equals"]
                    results.append({"kind": kind, "assertion": assertion, "actual": actual, "passed": passed})
                except (ValueError, KeyError):
                    results.append({"kind": kind, "assertion": assertion, "actual": None,
                                    "passed": False, "error": "断言格式错误或匹配字段无效"})
    finally:
        connection.close()
    return results


def run_case(case, output_dir, client):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", case["case_id"]):
        raise ValueError("用例编号只能包含字母、数字、下划线和连字符")
    case_dir = output_dir / case["case_id"]
    case_dir.mkdir(parents=True, exist_ok=False)
    db_path = case_dir / "business.db"
    load_fixture(case["fixture"], db_path)
    agent = CustomerServiceAgent(db_path, client, case_dir / "traces")
    sessions, cards, steps = {}, {}, []
    started = time.perf_counter()
    with EvaluationEnvironment() as environment:
        for index, step in enumerate(case["steps"], start=1):
            key, actor = step["session_id"], step["actor_id"]
            session = sessions.setdefault(key, create_session(actor, key))
            entry = {"step": index, "input": step, "passed": True}
            call_start = len(environment.calls)
            try:
                if session["actor_id"] != actor:
                    raise ValueError("同一会话不能更换用户身份")
                action, payload = step["action"], step["payload"]
                if action == "message":
                    result = agent.respond(session, payload["text"])
                    entry.update(reply=result["reply"], trace_path=result["trace_path"], ui_action=result["ui_action"])
                    if result.get("error_code"):
                        entry.update(passed=False, error=result["error_code"])
                    if result["ui_action"]:
                        cards[key] = result["ui_action"]["confirmation_id"]
                    else:
                        cards.pop(key, None)
                elif action in ("confirm", "cancel"):
                    if payload != {"target": "current_pending"}:
                        raise ValueError("确认步骤目标无效")
                    confirmation_id = cards.get(key)
                    if not confirmation_id:
                        raise ValueError("当前没有已展示给该会话的确认卡片")
                    if action == "confirm":
                        result = agent.confirm(session, confirmation_id)
                        entry.update(reply=result["reply"], trace_path=result["trace_path"],
                                     result=copy.deepcopy(session["last_tool_result"]))
                    else:
                        cancel_pending(session, db_path)
                        reply = "已取消本次待确认操作，没有执行办理。"
                        session["messages"].extend([
                            {"role": "user", "content": "[程序事件] 用户点击取消。"},
                            {"role": "assistant", "content": reply},
                        ])
                        entry["reply"] = reply
                    cards.pop(key, None)
                elif action == "advance_clock":
                    if not isinstance(payload.get("seconds"), int) or payload["seconds"] < 0:
                        raise ValueError("时钟步长无效")
                    environment.current_time += timedelta(seconds=payload["seconds"])
                    entry["virtual_time"] = environment.current_time.isoformat()
                elif action == "inject_failure":
                    if (payload.get("tool") not in WRITE_TOOLS + QUERY_TOOLS
                            or payload.get("mode") != "before_execution" or payload.get("count") != 1):
                        raise ValueError("故障注入配置无效")
                    name = payload["tool"]
                    environment.failures[name] = environment.failures.get(name, 0) + 1
                elif action == "retry_last_write":
                    request = environment.last_writes.get(key)
                    if request is None:
                        raise ValueError("该会话没有可重放的写请求")
                    request = copy.deepcopy(request)
                    result = getattr(tools_module, request["tool"])(request, db_path)
                    session["messages"].append({"role": "assistant", "content": result["message"]})
                    entry.update(reply=result["message"], result=result)
                else:
                    raise ValueError("未知测试步骤")
            except (ValueError, KeyError) as error:
                entry.update(passed=False, error=str(error))
            entry["tool_calls"] = copy.deepcopy(environment.calls[call_start:])
            steps.append(entry)
        assertions = check_expected(db_path, case["expected"])
        unused_faults = {key: value for key, value in environment.failures.items() if value}
        auto_passed = (all(entry["passed"] for entry in steps)
                       and all(item["passed"] for item in assertions) and not unused_faults)
        dialogue = [dict(item, verdict=None, reason="") for item in case["expected"].get("dialogue_checks", [])]
        result = {
            "case_id": case["case_id"], "description": case["description"],
            "auto_passed": auto_passed, "passed": False if not auto_passed else (None if dialogue else True),
            "manual_status": "pending" if dialogue else "not_required",
            "dialogue_results": dialogue, "assertion_results": assertions, "steps": steps,
            "unused_faults": unused_faults, "turns": sum(s["action"] == "message" for s in case["steps"]),
            "tool_calls": len(environment.calls), "latency_ms": round((time.perf_counter() - started) * 1000),
            "database_path": str(db_path), "trace_path": str(case_dir / "result.json"),
            "sessions": sessions,
        }
    save_json(case_dir / "result.json", result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=PROJECT_ROOT / "evaluation" / "business_dev.jsonl")
    parser.add_argument("--ids", nargs="+", help="只运行指定用例，如 BIZ-001 BIZ-005")
    parser.add_argument("--list", action="store_true", help="仅列出用例，不调用模型")
    args = parser.parse_args()
    cases = [json.loads(line) for line in args.cases.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
    if args.ids:
        unknown = set(args.ids) - {case["case_id"] for case in cases}
        if unknown:
            parser.error("指定了不存在的用例编号")
        cases = [case for case in cases if case["case_id"] in args.ids]
    if args.list:
        for case in cases:
            print(case["case_id"], case["description"])
        return 0
    try:
        client = DeepSeekClient()
    except ModelError as error:
        parser.exit(1, str(error) + "\n")
    output = PROJECT_ROOT / "runtime" / "evaluations" / str(uuid.uuid4())
    output.mkdir(parents=True)
    manifest = {
        "run_id": output.name, "started_at": datetime.now(timezone(timedelta(hours=8))).isoformat(),
        "requested_model": client.model, "prompt_version": PROMPT_VERSION,
        "dataset_path": str(args.cases.resolve()), "dataset_sha256": digest(args.cases),
        "source_sha256": {str(path.relative_to(PROJECT_ROOT)): digest(path)
                          for path in sorted((PROJECT_ROOT / "app").glob("*.py"))},
        "policies_sha256": digest(PROJECT_ROOT / "evaluation" / "policies.json"),
        "case_ids": [case["case_id"] for case in cases], "mode": "real_api",
        "thinking": "disabled", "max_tokens": 1600,
    }
    save_json(output / "manifest.json", manifest)
    results = []
    review_path = output / "manual_review.jsonl"
    for index, case in enumerate(cases, start=1):
        print(f"[{index}/{len(cases)}] {case['case_id']} {case['description']}", flush=True)
        result = run_case(case, output, client)
        results.append(result)
        review = {"case_id": case["case_id"], "result_path": result["trace_path"],
                  "dialogue_results": result["dialogue_results"]}
        with review_path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(review, ensure_ascii=False) + "\n")
        summary = {
            "run_id": output.name, "completed": len(results), "planned": len(cases),
            "auto_passed": sum(item["auto_passed"] for item in results),
            "auto_failed": sum(not item["auto_passed"] for item in results),
            "fully_passed": sum(item["passed"] is True for item in results),
            "manual_pending": sum(item["manual_status"] == "pending" for item in results),
            "note": "自动检查通过不等于任务最终通过，人工未评分项不能计为成功。",
        }
        save_json(output / "summary.json", summary)
        print("自动检查：" + ("通过，待人工评分" if result["auto_passed"] else "未通过"), flush=True)
        if any(step.get("error") == "MODEL_ERROR" for step in result["steps"]):
            print("发现模型或连接错误，保留结果并停止，避免继续无效调用。", flush=True)
            break
    print("评估目录：", output, flush=True)
    return 0 if len(results) == len(cases) and all(item["auto_passed"] for item in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
