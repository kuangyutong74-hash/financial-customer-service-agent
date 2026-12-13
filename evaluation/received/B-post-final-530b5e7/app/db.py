import sqlite3
from pathlib import Path


# 根据当前文件的位置定位项目目录，不依赖终端从哪里启动。
PROJECT_ROOT = Path(__file__).resolve().parent.parent
DB_PATH = PROJECT_ROOT / "runtime" / "service.db"


def get_connection(db_path=None):
    """建立数据库连接。"""
    target = Path(db_path) if db_path is not None else DB_PATH
    target.parent.mkdir(parents=True, exist_ok=True)

    connection = sqlite3.connect(target)

    # 查询结果可以通过列名读取，例如 row["auto_renew"]。
    connection.row_factory = sqlite3.Row

    # SQLite 每次连接都需要显式启用外键检查。
    connection.execute("PRAGMA foreign_keys = ON")

    return connection


def initialize_database(db_path=None, seed=True):
    """创建表，并在首次运行时写入模拟数据。"""
    connection = get_connection(db_path)

    try:
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    user_id TEXT PRIMARY KEY,
                    display_name TEXT NOT NULL
                )
            """)

            connection.execute("""
                CREATE TABLE IF NOT EXISTS memberships (
                    membership_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL UNIQUE,
                    auto_renew INTEGER NOT NULL
                        CHECK (auto_renew IN (0, 1)),
                    fee_fen INTEGER NOT NULL
                        CHECK (fee_fen >= 0),
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (user_id) REFERENCES users(user_id)
                )
            """)

            # 仅增加字段，不覆盖已有续费开关、退款、工单或使用量。
            columns = {row[1] for row in connection.execute("PRAGMA table_info(memberships)")}
            added_plan = "plan_id" not in columns
            additions = {
                "plan_id": "TEXT NOT NULL DEFAULT 'standard' CHECK (plan_id IN ('basic','standard','premium'))",
                "period_start": "TEXT NOT NULL DEFAULT '2026-12-01T00:00:00+08:00'",
                "period_end": "TEXT NOT NULL DEFAULT '2027-01-01T00:00:00+08:00'",
                "reports_used": "INTEGER NOT NULL DEFAULT 0 CHECK (reports_used >= 0)",
            }
            for name, declaration in additions.items():
                if name not in columns:
                    connection.execute(f"ALTER TABLE memberships ADD COLUMN {name} {declaration}")
            if added_plan:
                if connection.execute("SELECT 1 FROM memberships WHERE fee_fen NOT IN (0,2900,5900)").fetchone():
                    raise ValueError("旧会员费用无法映射套餐，请先人工核对数据")
                connection.execute("""
                    UPDATE memberships SET plan_id = CASE fee_fen
                    WHEN 0 THEN 'basic' WHEN 5900 THEN 'premium' ELSE 'standard' END
                """)
                connection.execute("UPDATE memberships SET auto_renew=0 WHERE plan_id='basic'")

            if not seed:
                return

            # 只在记录不存在时插入，不覆盖已经发生的业务修改。
            connection.execute("""
                INSERT INTO users (user_id, display_name)
                VALUES (?, ?)
                ON CONFLICT(user_id) DO NOTHING
            """, ("U001", "模拟用户小明"))

            connection.execute("""
                INSERT INTO memberships (
                    membership_id,
                    user_id,
                    auto_renew,
                    fee_fen,
                    updated_at
                )
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(membership_id) DO NOTHING
            """, (
                "M001",
                "U001",
                1,
                2900,
                "2026-12-01T10:00:00+08:00",
            ))
    finally:
        connection.close()

def initialize_operation_tables(db_path=None):
    """创建确认、去重和审计表，不修改现有会员数据。"""
    connection = get_connection(db_path)

    try:
        with connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS confirmations (
                    confirmation_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    actor_id TEXT NOT NULL,
                    tool TEXT NOT NULL,
                    arguments_json TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    status TEXT NOT NULL
                        CHECK (
                            status IN (
                                'awaiting_confirmation',
                                'succeeded',
                                'cancelled',
                                'expired',
                                'failed'
                            )
                        ),
                    idempotency_key TEXT NOT NULL UNIQUE,
                    FOREIGN KEY (actor_id)
                        REFERENCES users(user_id)
                )
            """)

            connection.execute("""
                CREATE UNIQUE INDEX IF NOT EXISTS
                    one_pending_confirmation_per_session
                ON confirmations(session_id)
                WHERE status = 'awaiting_confirmation'
            """)

            connection.execute("""
                CREATE TABLE IF NOT EXISTS audit_events (
                    event_id TEXT PRIMARY KEY,
                    request_id TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    actor_id TEXT NOT NULL,
                    tool TEXT NOT NULL,
                    arguments_json TEXT NOT NULL,
                    before_json TEXT NOT NULL,
                    after_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (actor_id)
                        REFERENCES users(user_id)
                )
            """)

            connection.execute("""
                CREATE TABLE IF NOT EXISTS operation_results (
                    idempotency_key TEXT PRIMARY KEY,
                    confirmation_id TEXT NOT NULL UNIQUE,
                    actor_id TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    tool TEXT NOT NULL,
                    arguments_json TEXT NOT NULL,
                    result_json TEXT NOT NULL,
                    event_id TEXT NOT NULL UNIQUE,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (confirmation_id)
                        REFERENCES confirmations(confirmation_id),
                    FOREIGN KEY (actor_id)
                        REFERENCES users(user_id),
                    FOREIGN KEY (event_id)
                        REFERENCES audit_events(event_id)
                )
            """)
    finally:
        connection.close()

def initialize_business_tables(db_path=None):
    """创建扣费、退款和工单表；用户和会员表必须已创建。"""
    connection = get_connection(db_path)
    try:
        with connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS charges (
                    charge_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(user_id),
                    membership_id TEXT NOT NULL REFERENCES memberships(membership_id),
                    amount_fen INTEGER NOT NULL CHECK (amount_fen >= 0),
                    charged_at TEXT NOT NULL,
                    status TEXT NOT NULL CHECK (status IN ('paid', 'refunded'))
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS refunds (
                    refund_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(user_id),
                    charge_id TEXT NOT NULL REFERENCES charges(charge_id),
                    reason TEXT NOT NULL,
                    status TEXT NOT NULL CHECK (status IN (
                        'submitted', 'processing', 'succeeded', 'rejected'
                    )),
                    created_at TEXT NOT NULL
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS tickets (
                    ticket_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(user_id),
                    category TEXT NOT NULL CHECK (category IN (
                        'billing', 'refund', 'technical', 'other'
                    )),
                    summary TEXT NOT NULL,
                    known_facts TEXT NOT NULL,
                    pending_items TEXT NOT NULL,
                    status TEXT NOT NULL CHECK (status IN ('open', 'processing', 'closed')),
                    created_at TEXT NOT NULL
                )
            """)
    finally:
        connection.close()


if __name__ == "__main__":
    initialize_database()
    initialize_operation_tables()
    initialize_business_tables()
    connection = get_connection()
    try:
        rows = connection.execute("""
            SELECT
                u.display_name,
                m.membership_id,
                m.auto_renew,
                m.fee_fen
            FROM memberships AS m
            JOIN users AS u ON u.user_id = m.user_id
        """).fetchall()

        print("数据库位置：", DB_PATH)
        for row in rows:
            print(dict(row))
    finally:
        connection.close()
