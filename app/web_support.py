"""网页的数据库初始化与当前模拟账户状态查询。"""

import json

from app.agent import CustomerServiceAgent
from app.db import PROJECT_ROOT, get_connection, initialize_database
from app.load_fixture import load_fixture
from app.membership import query_entitlements
from app.add_demo_users import add_demo_users


DEFAULT_WEB_DB = PROJECT_ROOT / "runtime" / "web.db"


def ensure_web_database():
    if not DEFAULT_WEB_DB.exists():
        fixture = json.loads(
            (PROJECT_ROOT / "evaluation" / "membership_fixtures.json").read_text(encoding="utf-8-sig")
        )
        try:
            load_fixture(fixture, DEFAULT_WEB_DB)
        except ValueError:
            # 另一浏览器会话可能刚完成初始化；已有库不覆盖。
            connection = get_connection(DEFAULT_WEB_DB)
            try:
                if not connection.execute("SELECT COUNT(*) FROM users").fetchone()[0]:
                    raise
            finally:
                connection.close()
    initialize_database(DEFAULT_WEB_DB, seed=False)
    add_demo_users(DEFAULT_WEB_DB)
    return DEFAULT_WEB_DB


def create_web_agent(db_path):
    return CustomerServiceAgent(db_path)


def account_snapshot(db_path, actor_id):
    connection = get_connection(db_path)
    try:
        connection.execute("PRAGMA query_only = ON")
        membership = connection.execute(
            "SELECT membership_id, auto_renew, fee_fen FROM memberships WHERE user_id = ?", (actor_id,)
        ).fetchone()
        refunds = connection.execute("""
            SELECT refund_id, charge_id, status FROM refunds
            WHERE user_id = ? ORDER BY created_at DESC, refund_id LIMIT 5
        """, (actor_id,)).fetchall()
        tickets = connection.execute("""
            SELECT ticket_id, summary, status FROM tickets
            WHERE user_id = ? ORDER BY created_at DESC, ticket_id LIMIT 5
        """, (actor_id,)).fetchall()
        return {
            "membership": dict(membership) if membership else None,
            "entitlements": query_entitlements(actor_id, db_path),
            "refunds": [dict(row) for row in refunds],
            "tickets": [dict(row) for row in tickets],
        }
    finally:
        connection.close()


def demo_users(db_path):
    connection = get_connection(db_path)
    try:
        return [dict(row) for row in connection.execute("SELECT user_id, display_name FROM users ORDER BY user_id")]
    finally:
        connection.close()
