import json
import sqlite3

from app.db import get_connection
import uuid
from datetime import datetime, timedelta, timezone


CHINA_TZ = timezone(timedelta(hours=8))


def now():
    return datetime.now(CHINA_TZ)


def create_session(actor_id, session_id=None):
    """创建一个独立会话。"""
    return {
        "session_id": session_id or str(uuid.uuid4()),
        "actor_id": actor_id,
        "messages": [],
        "current_intent": "unknown",
        "known_facts": {
            "charge_id": None,
            "refund_id": None,
            "ticket_id": None,
            "membership_id": None,
        },
        "pending_operation": None,
        "last_tool_result": None,
        "handoff": None,
    }


def prepare_cancel_renewal(session, membership, db_path=None):
    """根据查询到的会员记录，准备取消续费操作。"""
    # 新的操作替换旧操作，使旧确认编号失效。
    cancel_pending(session, db_path)
    session["current_intent"] = "cancel_renewal"

    session["known_facts"]["membership_id"] = {
        "value": membership["membership_id"],
        "source": "tool",
        "verified": True,
    }

    if not membership["auto_renew"]:
        return {
            "reply": "您的自动续费已经关闭，无需重复办理。",
            "ui_action": None,
        }

    return _prepare_operation(
        session, "cancel_auto_renew", {"membership_id": membership["membership_id"]},
        "关闭自动续费；不退还既有扣费，不影响当期会员权益。", db_path,
    )


def prepare_refund(session, charge_id, reason, db_path=None):
    """新退款诉求先废弃旧确认，符合条件才生成新的确认卡片。"""
    from app.tools import check_refund_eligibility

    cancel_pending(session, db_path)
    session["current_intent"] = "refund"
    result = check_refund_eligibility(session["actor_id"], charge_id, db_path)
    if result.get('code') == 'ALREADY_EXISTS' and (result.get('data') or {}).get('refund_id'):
        for field in ('charge_id','refund_id'):
            session['known_facts'][field] = {'value':result['data'][field], 'source':'tool', 'verified':True}
    if not result["ok"]:
        if result.get('code') == 'ALREADY_EXISTS' and result.get('data'):
            from app.service_replies import existing_refund_reply
            return {'reply':existing_refund_reply(result['data']), 'ui_action':None, 'code':result['code']}
        return {"reply": result["message"], "ui_action": None, "code": result["code"]}
    if not isinstance(reason, str) or not reason.strip():
        return {"reply": "请说明退款原因。", "ui_action": None, "code": "INVALID_ARGUMENT"}
    session["known_facts"]["charge_id"] = {"value": charge_id, "source": "tool", "verified": True}
    return _prepare_operation(
        session, "submit_refund", {"charge_id": charge_id, "reason": reason},
        f"为扣费 {charge_id} 提交退款申请，原因：{reason}。提交不代表已到账。", db_path,
    )


def prepare_ticket(session, category, summary, known_facts, pending_items, db_path=None):
    """交接摘要先展示给用户，未成功创建时不填写工单编号。"""
    from app.tools import valid_ticket_arguments

    cancel_pending(session, db_path)
    session["current_intent"] = "handoff"
    session["handoff"] = None
    arguments = {
        "category": category, "summary": summary,
        "known_facts": known_facts, "pending_items": pending_items,
    }
    if not valid_ticket_arguments(arguments):
        return {"reply": "请提供有效的工单类别、问题摘要和文本列表。", "code": "INVALID_ARGUMENT", "ui_action": None}
    # 独立副本，避免调用方修改列表导致确认内容悄悄改变。
    arguments = json.loads(json.dumps(arguments, ensure_ascii=False))
    session["handoff"] = {
        "reason": summary, "known_facts": list(arguments["known_facts"]),
        "pending_items": list(arguments["pending_items"]), "ticket_id": None,
    }
    display = (
        f"创建人工核查工单，类别：{category}；摘要：{summary}。"
        f"已知信息：{'；'.join(known_facts) or '暂无'}。"
        f"待核查：{'；'.join(pending_items) or '暂无'}。"
        "创建后等待处理，不代表人工已接单。"
    )
    return _prepare_operation(session, "create_ticket", arguments, display, db_path)


def _prepare_operation(session, tool, arguments, summary, db_path=None):
    """调用方已取消旧确认并完成预检查。"""
    created_at = now()

    pending = {
        "confirmation_id": str(uuid.uuid4()),
        "tool": tool,
        "arguments": arguments,
        "summary": summary,
        "created_at": created_at.isoformat(),
        "expires_at": (
            created_at + timedelta(minutes=5)
        ).isoformat(),
        "status": "awaiting_confirmation",
        "idempotency_key": str(uuid.uuid4()),
    }
    connection = get_connection(db_path)

    try:
        with connection:
            connection.execute("""
                INSERT INTO confirmations (
                    confirmation_id,
                    session_id,
                    actor_id,
                    tool,
                    arguments_json,
                    summary,
                    created_at,
                    expires_at,
                    status,
                    idempotency_key
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                pending["confirmation_id"],
                session["session_id"],
                session["actor_id"],
                pending["tool"],
                json.dumps(
                    pending["arguments"],
                    ensure_ascii=False,
                    sort_keys=True,
                ),
                pending["summary"],
                pending["created_at"],
                pending["expires_at"],
                pending["status"],
                pending["idempotency_key"],
            ))
    finally:
        connection.close()
    session["pending_operation"] = pending

    return {
        "reply": "请确认办理内容：" + summary,
        "ui_action": {
            "type": "confirm_operation",
            "confirmation_id": pending["confirmation_id"],
            "summary": pending["summary"],
            "expires_at": pending["expires_at"],
        },
    }


def check_confirmation(session, confirmation_id, db_path=None):
    """从数据库检查确认，不执行业务操作。"""
    connection = get_connection(db_path)

    try:
        with connection:
            row = connection.execute("""
                SELECT status, expires_at
                FROM confirmations
                WHERE confirmation_id = ?
                  AND session_id = ?
                  AND actor_id = ?
            """, (
                confirmation_id,
                session["session_id"],
                session["actor_id"],
            )).fetchone()

            if row is None:
                return {
                    "ok": False,
                    "code": "CONFIRMATION_MISMATCH",
                }

            if row["status"] == "expired":
                return {
                    "ok": False,
                    "code": "CONFIRMATION_EXPIRED",
                }

            if row["status"] != "awaiting_confirmation":
                return {
                    "ok": False,
                    "code": "STATE_CONFLICT",
                }

            expires_at = datetime.fromisoformat(row["expires_at"])

            if now() >= expires_at:
                connection.execute("""
                    UPDATE confirmations
                    SET status = 'expired'
                    WHERE confirmation_id = ?
                      AND status = 'awaiting_confirmation'
                """, (confirmation_id,))

                session["pending_operation"] = None

                return {
                    "ok": False,
                    "code": "CONFIRMATION_EXPIRED",
                }

            return {
                "ok": True,
                "code": "OK",
            }
    finally:
        connection.close()

def cancel_pending(session, db_path=None):
    """取消当前会话中尚未执行的操作。"""
    connection = get_connection(db_path)

    try:
        with connection:
            connection.execute("""
                UPDATE confirmations
                SET status = 'cancelled'
                WHERE session_id = ?
                  AND actor_id = ?
                  AND status = 'awaiting_confirmation'
            """, (
                session["session_id"],
                session["actor_id"],
            ))
    finally:
        connection.close()

    session["pending_operation"] = None

def confirm_cancel_renewal(session, confirmation_id, db_path=None):
    """保留旧入口；只允许取消续费。"""
    return confirm_operation(session, confirmation_id, db_path, expected_tool="cancel_auto_renew")


def confirm_operation(session, confirmation_id, db_path=None, expected_tool=None):
    """网页确认按钮通用入口，操作参数和身份不由模型提供。"""
    from app.tools import cancel_auto_renew, submit_refund, create_ticket

    connection = get_connection(db_path)
    try:
        row = connection.execute("""
            SELECT tool, arguments_json, idempotency_key FROM confirmations
            WHERE confirmation_id = ? AND session_id = ? AND actor_id = ?
        """, (confirmation_id, session["session_id"], session["actor_id"])).fetchone()
    finally:
        connection.close()

    request = {
        "request_id": str(uuid.uuid4()),
        "session_id": session["session_id"],
        "actor_id": session["actor_id"],
        "tool": row["tool"] if row else "cancel_auto_renew",
        "arguments": json.loads(row["arguments_json"]) if row else {},
        "confirmation_id": confirmation_id,
        "idempotency_key": row["idempotency_key"] if row else None,
    }
    handlers = {
        "cancel_auto_renew": cancel_auto_renew,
        "submit_refund": submit_refund, "create_ticket": create_ticket,
    }
    if row is None or row["tool"] not in handlers or (expected_tool and row["tool"] != expected_tool):
        result = {
            "request_id": request["request_id"], "ok": False,
            "code": "CONFIRMATION_MISMATCH", "message": "确认不属于当前用户和会话。",
            "data": None, "event_id": None,
        }
    else:
        try:
            result = handlers[row["tool"]](request, db_path)
        except sqlite3.DatabaseError:
            # 工具事务已回滚；对网页返回明确失败，保留原确认以便核验或重试。
            result = {
                "request_id": request["request_id"], "ok": False,
                "code": "TOOL_UNAVAILABLE", "message": "数据库操作失败，未确认办理成功，请使用原请求核验或重试。",
                "data": None, "event_id": None,
            }
    session["last_tool_result"] = result
    pending = session["pending_operation"]
    if (pending and pending["confirmation_id"] == confirmation_id
            and result["code"] != "TOOL_UNAVAILABLE"):
        if not result["ok"]:
            connection = get_connection(db_path)
            try:
                with connection:
                    connection.execute("""
                        UPDATE confirmations SET status = 'failed'
                        WHERE confirmation_id = ? AND status = 'awaiting_confirmation'
                          AND actor_id = ? AND session_id = ?
                    """, (confirmation_id, session["actor_id"], session["session_id"]))
            finally:
                connection.close()
        session["pending_operation"] = None
    if result["ok"] and result["data"].get("refund_id"):
        session["known_facts"]["refund_id"] = {
            "value": result["data"]["refund_id"], "source": "tool", "verified": True,
        }
    if result["ok"] and result["data"].get("ticket_id"):
        session["known_facts"]["ticket_id"] = {
            "value": result["data"]["ticket_id"], "source": "tool", "verified": True,
        }
        # 从持久化确认恢复本次交接内容，避免重放旧请求时使用其他摘要。
        arguments = request["arguments"]
        session["handoff"] = {
            "reason": arguments["summary"], "known_facts": arguments["known_facts"],
            "pending_items": arguments["pending_items"], "ticket_id": result["data"]["ticket_id"],
        }
    return result


if __name__ == "__main__":
    import json

    from app.tools import get_membership

    session = create_session("U001")

    request = {
        "request_id": str(uuid.uuid4()),
        "session_id": session["session_id"],
        "actor_id": session["actor_id"],
        "tool": "get_membership",
        "arguments": {},
        "confirmation_id": None,
        "idempotency_key": None,
    }

    result = get_membership(request)
    session["last_tool_result"] = result

    if not result["ok"]:
        print(result["message"])
    else:
        response = prepare_cancel_renewal(
            session,
            result["data"],
        )

        print("准备办理：")
        print(json.dumps(response, ensure_ascii=False, indent=2))

        if response["ui_action"] is not None:
            confirmation_id = response["ui_action"]["confirmation_id"]

            print("\n检查正确的确认编号：")
            print(check_confirmation(session, confirmation_id))

            print("\n检查错误的确认编号：")
            print(check_confirmation(session, "wrong-id"))

            cancel_pending(session)

            print("\n取消办理后，再检查旧编号：")
            print(check_confirmation(session, confirmation_id))
