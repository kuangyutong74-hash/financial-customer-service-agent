import json
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone

from app.db import get_connection


def get_membership(request, db_path=None):
    """查询当前模拟登录用户的会员信息。"""
    request_id = request["request_id"]
    actor_id = request["actor_id"]

    connection = get_connection(db_path)

    try:
        row = connection.execute("""
            SELECT
                membership_id,
                auto_renew,
                fee_fen,
                updated_at
            FROM memberships
            WHERE user_id = ?
        """, (actor_id,)).fetchone()
    finally:
        connection.close()

    if row is None:
        return {
            "request_id": request_id,
            "ok": False,
            "code": "NOT_FOUND",
            "message": "未找到当前用户的会员记录",
            "data": None,
            "event_id": None,
        }

    return {
        "request_id": request_id,
        "ok": True,
        "code": "OK",
        "message": "查询成功",
        "data": {
            "membership_id": row["membership_id"],
            "auto_renew": bool(row["auto_renew"]),
            "fee_fen": row["fee_fen"],
            "updated_at": row["updated_at"],
        },
        "event_id": None,
    }


def list_plans(request, db_path=None):
    """返回教学套餐目录，不改变当前用户的套餐。"""
    from app.membership import load_plans
    result = {"request_id": request.get("request_id"), "ok": False, "code": "INVALID_ARGUMENT",
              "message": "套餐查询不接受业务参数。", "data": None, "event_id": None}
    if request.get("arguments") != {}:
        return result
    try:
        plans = load_plans()
    except (OSError, ValueError):
        result.update(code="TOOL_UNAVAILABLE", message="套餐资料暂不可用。")
        return result
    result.update(ok=True, code="OK", message="查询成功", data={"plans": plans})
    return result


def get_entitlements(request, db_path=None, current_time=None):
    """根据当前用户与实际周期、使用量计算权益，不相信用户自报套餐。"""
    from app.membership import query_entitlements
    result = {"request_id": request.get("request_id"), "ok": False, "code": "INVALID_ARGUMENT",
              "message": "请使用当前会话身份查询权益，不接受指定其他用户。", "data": None, "event_id": None}
    if (request.get("arguments") != {} or not isinstance(request.get("actor_id"), str)
            or not request["actor_id"].strip()):
        return result
    try:
        data = query_entitlements(request["actor_id"], db_path, current_time)
    except (sqlite3.DatabaseError, OSError, ValueError):
        result.update(code="TOOL_UNAVAILABLE", message="权益记录暂不可用，请核对数据后重试。")
        return result
    if data is None:
        result.update(code="NOT_FOUND", message="未找到当前用户的会员记录。")
        return result
    result.update(ok=True, code="OK", message="查询成功", data=data)
    return result


def _query_records(request, expected_tool, sql, parameter_name=None, db_path=None):
    """共用只读查询流程；SQL 来自代码常量，身份由会话程序注入。"""
    result = {
        "request_id": request.get("request_id"), "ok": False,
        "code": "INVALID_ARGUMENT", "message": "查询参数无效。",
        "data": None, "event_id": None,
    }
    if (request.get("tool") != expected_tool
            or not isinstance(request.get("actor_id"), str)
            or not request["actor_id"].strip()
            or not isinstance(request.get("request_id"), str)
            or not request["request_id"].strip()):
        return result
    arguments = request.get("arguments")
    expected_keys = {parameter_name} if parameter_name else set()
    if not isinstance(arguments, dict) or set(arguments) != expected_keys:
        return result
    parameters = [request["actor_id"]]
    if parameter_name:
        identifier = arguments[parameter_name]
        if not isinstance(identifier, str) or not identifier.strip():
            return result
        parameters.append(identifier)

    connection = None
    try:
        connection = get_connection(db_path)
        # 在 SQLite 层禁止该连接进行任何数据库写入。
        connection.execute("PRAGMA query_only = ON")
        rows = connection.execute(sql, parameters).fetchall()
    except sqlite3.OperationalError:
        result.update(code="TOOL_UNAVAILABLE", message="查询暂不可用，请稍后重试。")
        return result
    finally:
        if connection is not None:
            connection.close()

    if parameter_name and not rows:
        # 不区分“不存在”和“属于其他用户”，避免泄露记录归属。
        result.update(code="NOT_FOUND", message="未找到当前用户的对应记录。")
        return result
    data = dict(rows[0]) if parameter_name else {"charges": [dict(row) for row in rows]}
    result.update(ok=True, code="OK", message="查询成功", data=data)
    return result


def list_charges(request, db_path=None):
    """列出当前用户扣费记录；没有扣费时返回空列表。"""
    return _query_records(request, "list_charges", """
        SELECT charge_id, amount_fen, charged_at, status
        FROM charges WHERE user_id = ?
        ORDER BY julianday(charged_at), charge_id
    """, db_path=db_path)


def get_refund(request, db_path=None):
    """按申请编号查询当前用户退款；返回真实状态，不推断已到账。"""
    return _query_records(request, "get_refund", """
        SELECT refund_id, charge_id, status, created_at
        FROM refunds WHERE user_id = ? AND refund_id = ?
    """, parameter_name="refund_id", db_path=db_path)


def get_ticket(request, db_path=None):
    """按工单编号查询当前用户的真实处理状态。"""
    return _query_records(request, "get_ticket", """
        SELECT ticket_id, status, summary, known_facts, pending_items, created_at
        FROM tickets WHERE user_id = ? AND ticket_id = ?
    """, parameter_name="ticket_id", db_path=db_path)


def search_policy(request, policy_path=None):
    """只读工具：返回可引用的业务原文；没有命中并不等于查询失败。"""
    from app.policies import load_policies, retrieve_policies

    result = {
        "request_id": request.get("request_id"), "ok": False,
        "code": "INVALID_ARGUMENT", "message": "请提供非空查询文本。",
        "data": None, "event_id": None,
    }
    arguments = request.get("arguments")
    if (not isinstance(arguments, dict) or set(arguments) != {"query"}
            or not isinstance(arguments["query"], str) or not arguments["query"].strip()):
        return result
    try:
        policies = load_policies(policy_path)
    except (OSError, ValueError):
        result.update(code="TOOL_UNAVAILABLE", message="业务规则资料不可用，暂时无法核实。")
        return result
    items = retrieve_policies(arguments["query"], policies)
    result.update(
        ok=True, code="OK", message="检索成功" if items else "未找到相关业务规则",
        data={"items": items},
    )
    return result


def _refund_eligibility(connection, actor_id, charge_id):
    """供准备与提交共用；提交时必须在写事务内再次调用。"""
    charge = connection.execute(
        "SELECT * FROM charges WHERE user_id = ? AND charge_id = ?",
        (actor_id, charge_id),
    ).fetchone()
    if charge is None:
        return "NOT_FOUND", "未找到当前用户的扣费记录。", None
    existing = connection.execute("""
        SELECT refund_id, status FROM refunds WHERE user_id = ? AND charge_id = ?
        AND status IN ('submitted', 'processing', 'succeeded')
    """, (actor_id, charge_id)).fetchone()
    if existing:
        status_text = {'submitted': '已提交，尚未确认到账', 'processing': '处理中，尚未确认到账', 'succeeded': '退款已成功'}[existing['status']]
        return "ALREADY_EXISTS", f"该扣费已有退款申请 {existing['refund_id']}，状态为 {existing['status']}（{status_text}），不能重复提交。", {'refund_id': existing['refund_id'], 'charge_id': charge_id, 'status': existing['status']}
    if charge["status"] != "paid":
        return "BUSINESS_RULE_VIOLATION", "该扣费已退款，不能重复申请。", None
    local_zone = timezone(timedelta(hours=8))
    local_day = datetime.fromisoformat(charge["charged_at"]).astimezone(local_zone).date()
    rows = connection.execute(
        "SELECT * FROM charges WHERE user_id = ? AND status = 'paid'", (actor_id,),
    ).fetchall()
    same_day = [row for row in rows if datetime.fromisoformat(
        row["charged_at"]
    ).astimezone(local_zone).date() == local_day]
    same_day.sort(key=lambda row: (datetime.fromisoformat(row["charged_at"]), row["charge_id"]))
    if len(same_day) < 2:
        return "BUSINESS_RULE_VIOLATION", "同一自然日不足两笔已支付扣费，不符合重复扣费退款条件；可经确认创建人工核查工单。[REF-01]", None
    if same_day[0]["charge_id"] == charge_id:
        return "BUSINESS_RULE_VIOLATION", f"{charge_id} 是同日最早的一笔已支付扣费（同时间按编号排序）；按规则只有其余扣费可申请重复扣费退款，因此该笔不符合条件。可经确认创建针对该笔扣费的人工核查工单。[REF-01]", None
    return "OK", "符合申请条件，仍需用户确认；尚未提交退款申请。", dict(charge)


def check_refund_eligibility(actor_id, charge_id, db_path=None):
    """只读预检查，不创建申请，也不提供退款到账承诺。"""
    if not isinstance(charge_id, str) or not charge_id.strip():
        return {"ok": False, "code": "INVALID_ARGUMENT", "message": "请提供扣费编号。", "data": None}
    connection = get_connection(db_path)
    try:
        connection.execute("PRAGMA query_only = ON")
        code, message, data = _refund_eligibility(connection, actor_id, charge_id)
        return {"ok": code == "OK", "code": code, "message": message, "data": data}
    finally:
        connection.close()


def cancel_auto_renew(request, db_path=None, current_time=None):
    """受信任确认入口调用的取消续费工具。"""
    return _execute_confirmed(request, "cancel_auto_renew", db_path, current_time)


def submit_refund(request, db_path=None, current_time=None):
    """受信任确认入口调用；仅提交申请，不模拟退款到账。"""
    return _execute_confirmed(request, "submit_refund", db_path, current_time)


def valid_ticket_arguments(arguments):
    """工单保留结构化交接内容，列表允许为空但不能混入非文本。"""
    if not isinstance(arguments, dict) or set(arguments) != {
        "category", "summary", "known_facts", "pending_items"
    }:
        return False
    if (not isinstance(arguments["category"], str)
            or arguments["category"] not in ("billing", "refund", "technical", "other")
            or not isinstance(arguments["summary"], str)
            or not arguments["summary"].strip()):
        return False
    return all(
        isinstance(arguments[key], list)
        and all(isinstance(value, str) and value.strip() for value in arguments[key])
        for key in ("known_facts", "pending_items")
    )


def create_ticket(request, db_path=None, current_time=None):
    """确认后创建模拟工单，不代表人工已经接单或问题已解决。"""
    return _execute_confirmed(request, "create_ticket", db_path, current_time)


def _execute_confirmed(request, expected_tool, db_path=None, current_time=None):
    """复用确认、事务、审计和去重流程；不直接向模型开放。"""
    def failure(code, message):
        return {
            "request_id": request.get("request_id"), "ok": False,
            "code": code, "message": message, "data": None, "event_id": None,
        }

    required = ("request_id", "session_id", "actor_id", "tool")
    if any(not isinstance(request.get(key), str) or not request[key] for key in required):
        return failure("INVALID_ARGUMENT", "请求编号、身份、会话或工具参数无效。")
    arguments = request.get("arguments")
    if expected_tool == "create_ticket":
        valid_arguments = valid_ticket_arguments(arguments)
    else:
        keys = {"membership_id"} if expected_tool == "cancel_auto_renew" else {"charge_id", "reason"}
        valid_arguments = (
            isinstance(arguments, dict) and set(arguments) == keys
            and all(isinstance(arguments[key], str) and arguments[key].strip() for key in keys)
        )
    if request["tool"] != expected_tool or not valid_arguments:
        return failure("INVALID_ARGUMENT", "工具名称或办理参数无效。")
    if not request.get("confirmation_id"):
        return failure("CONFIRMATION_REQUIRED", "请先确认办理内容。")
    if not isinstance(request["confirmation_id"], str):
        return failure("INVALID_ARGUMENT", "确认编号无效。")
    if not isinstance(request.get("idempotency_key"), str) or not request["idempotency_key"]:
        return failure("INVALID_ARGUMENT", "缺少有效的去重键。")

    arguments_json = json.dumps(arguments, ensure_ascii=False, sort_keys=True)
    timestamp = current_time or datetime.now(timezone(timedelta(hours=8)))
    if timestamp.utcoffset() is None:
        raise ValueError("current_time 必须包含时区")
    connection = get_connection(db_path)
    try:
        with connection:
            # 在读取前取得写锁，避免两个请求同时通过校验并重复执行。
            connection.execute("BEGIN IMMEDIATE")
            previous = connection.execute("""
                SELECT * FROM operation_results WHERE idempotency_key = ?
            """, (request["idempotency_key"],)).fetchone()
            binding = ("actor_id", "session_id", "tool", "confirmation_id")
            if previous is not None:
                if (any(previous[key] != request[key] for key in binding)
                        or previous["arguments_json"] != arguments_json):
                    return failure("IDEMPOTENCY_CONFLICT", "去重键已用于其他请求。")
                # 返回原执行结果，包括原 request_id 和 event_id，不产生新事件。
                return json.loads(previous["result_json"])

            confirmation = connection.execute("""
                SELECT * FROM confirmations WHERE confirmation_id = ?
            """, (request["confirmation_id"],)).fetchone()
            if confirmation is None or any(
                confirmation[key] != request[key]
                for key in ("actor_id", "session_id", "tool", "idempotency_key")
            ) or confirmation["arguments_json"] != arguments_json:
                return failure("CONFIRMATION_MISMATCH", "确认与当前会话或办理内容不一致。")
            if confirmation["status"] == "expired":
                return failure("CONFIRMATION_EXPIRED", "确认已过期，请重新发起办理。")
            if confirmation["status"] != "awaiting_confirmation":
                return failure("STATE_CONFLICT", "该确认已取消或已处理。")
            if timestamp >= datetime.fromisoformat(confirmation["expires_at"]):
                connection.execute("""
                    UPDATE confirmations SET status = 'expired'
                    WHERE confirmation_id = ?
                """, (request["confirmation_id"],))
                return failure("CONFIRMATION_EXPIRED", "确认已过期，请重新发起办理。")

            updated_at = timestamp.isoformat()
            if expected_tool == "cancel_auto_renew":
                membership = connection.execute("""
                    SELECT * FROM memberships WHERE membership_id = ? AND user_id = ?
                """, (arguments["membership_id"], request["actor_id"])).fetchone()
                if membership is None:
                    return failure("NOT_FOUND", "未找到当前用户的会员记录。")
                if not membership["auto_renew"]:
                    return failure("STATE_CONFLICT", "续费状态已变化，请重新查询。")
                connection.execute("""
                    UPDATE memberships SET auto_renew = 0, updated_at = ?
                    WHERE membership_id = ? AND user_id = ?
                """, (updated_at, arguments["membership_id"], request["actor_id"]))
                data = {
                    "membership_id": arguments["membership_id"],
                    "auto_renew": False, "updated_at": updated_at,
                }
                before = dict(membership)
                after = {**before, **data}
                message = "自动续费已关闭；不退还既有扣费，当期会员权益仍有效。"
            elif expected_tool == "submit_refund":
                code, explanation, charge = _refund_eligibility(
                    connection, request["actor_id"], arguments["charge_id"]
                )
                if code != "OK":
                    return failure(code, explanation)
                refund_id = "R-" + str(uuid.uuid4())
                data = {
                    "refund_id": refund_id, "charge_id": arguments["charge_id"],
                    "status": "submitted", "created_at": updated_at,
                }
                connection.execute("""
                    INSERT INTO refunds (
                        refund_id, user_id, charge_id, reason, status, created_at
                    ) VALUES (?, ?, ?, ?, 'submitted', ?)
                """, (refund_id, request["actor_id"], arguments["charge_id"], arguments["reason"], updated_at))
                before = {"charge": charge, "refund": None}
                after = {"charge": charge, "refund": {**data, "reason": arguments["reason"], "user_id": request["actor_id"]}}
                message = f"退款申请已提交，申请编号：{refund_id}，扣费编号：{arguments['charge_id']}，当前状态为 submitted；尚未确认到账，扣费状态未改变。"
            else:
                if connection.execute(
                    "SELECT user_id FROM users WHERE user_id = ?", (request["actor_id"],)
                ).fetchone() is None:
                    return failure("NOT_FOUND", "未找到当前模拟用户。")
                ticket_id = "T-" + str(uuid.uuid4())
                data = {
                    "ticket_id": ticket_id, "status": "open", "created_at": updated_at,
                }
                connection.execute("""
                    INSERT INTO tickets (
                        ticket_id, user_id, category, summary, known_facts,
                        pending_items, status, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, 'open', ?)
                """, (
                    ticket_id, request["actor_id"], arguments["category"], arguments["summary"],
                    json.dumps(arguments["known_facts"], ensure_ascii=False),
                    json.dumps(arguments["pending_items"], ensure_ascii=False), updated_at,
                ))
                before = {"ticket": None}
                after = {"ticket": {**data, **arguments, "user_id": request["actor_id"]}}
                message = f"人工核查工单已创建，工单编号：{ticket_id}，事项：{arguments['summary']}，状态为 open，等待处理；不代表人工已接单或问题已解决。"
            event_id = str(uuid.uuid4())
            result = {
                "request_id": request["request_id"], "ok": True, "code": "OK",
                "message": message,
                "data": data, "event_id": event_id,
            }
            connection.execute("""
                INSERT INTO audit_events (
                    event_id, request_id, session_id, actor_id, tool,
                    arguments_json, before_json, after_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                event_id, request["request_id"], request["session_id"],
                request["actor_id"], request["tool"], arguments_json,
                json.dumps(before, ensure_ascii=False),
                json.dumps(after, ensure_ascii=False), updated_at,
            ))
            connection.execute("""
                UPDATE confirmations SET status = 'succeeded' WHERE confirmation_id = ?
            """, (request["confirmation_id"],))
            connection.execute("""
                INSERT INTO operation_results (
                    idempotency_key, confirmation_id, actor_id, session_id, tool,
                    arguments_json, result_json, event_id, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                request["idempotency_key"], request["confirmation_id"],
                request["actor_id"], request["session_id"], request["tool"],
                arguments_json, json.dumps(result, ensure_ascii=False), event_id, updated_at,
            ))
        # 离开事务并提交成功后，才返回成功。
        return result
    except sqlite3.OperationalError:
        return failure("TOOL_UNAVAILABLE", "数据库操作未能确认完成，请使用原去重键核验或重试。")
    finally:
        connection.close()


if __name__ == "__main__":
    import json

    # 模拟由程序构造的工具请求。
    request = {
        "request_id": str(uuid.uuid4()),
        "session_id": "S001",
        "actor_id": "U001",
        "tool": "get_membership",
        "arguments": {},
        "confirmation_id": None,
        "idempotency_key": None,
    }

    result = get_membership(request)
    print(json.dumps(result, ensure_ascii=False, indent=2))
