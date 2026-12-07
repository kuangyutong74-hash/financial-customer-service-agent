"""将 B 的初始数据导入空数据库，默认使用独立的 integration.db。"""

import argparse
import json
from pathlib import Path

from app.membership import membership_defaults

from app.db import (
    DB_PATH,
    PROJECT_ROOT,
    get_connection,
    initialize_database,
    initialize_business_tables,
    initialize_operation_tables,
)


# 固定表名和字段，避免把外部数据中的字段直接拼进 SQL。
COLUMNS = {
    "users": ("user_id", "display_name"),
    "memberships": (
        "membership_id", "user_id", "auto_renew", "fee_fen", "updated_at",
    ),
    "charges": (
        "charge_id", "user_id", "membership_id", "amount_fen", "charged_at", "status",
    ),
    "refunds": (
        "refund_id", "user_id", "charge_id", "reason", "status", "created_at",
    ),
    "tickets": (
        "ticket_id", "user_id", "category", "summary", "known_facts",
        "pending_items", "status", "created_at",
    ),
}


def load_fixture(fixture, db_path):
    """只导入空数据库；任一记录失败，整批数据回滚。"""
    db_path = Path(db_path).resolve()
    if db_path == DB_PATH.resolve():
        raise ValueError("请使用独立数据库，不向 service.db 导入评估数据。")

    initialize_database(db_path, seed=False)
    initialize_business_tables(db_path)
    initialize_operation_tables(db_path)

    connection = get_connection(db_path)
    try:
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            for table in (*COLUMNS, "confirmations", "audit_events", "operation_results"):
                if connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]:
                    raise ValueError("目标数据库已有数据，请使用新的数据库文件名。")

            for table, columns in COLUMNS.items():
                placeholders = ", ".join("?" for _ in columns)
                sql = (
                    f"INSERT INTO {table} ({', '.join(columns)}) "
                    f"VALUES ({placeholders})"
                )
                for record in fixture[table]:
                    values = []
                    for column in columns:
                        value = record[column]
                        if column in ("known_facts", "pending_items"):
                            value = json.dumps(value, ensure_ascii=False)
                        values.append(value)
                    connection.execute(sql, values)
                    if table == "memberships":
                        details = membership_defaults(record)
                        connection.execute("""
                            UPDATE memberships SET plan_id=?, period_start=?, period_end=?, reports_used=?
                            WHERE membership_id=?
                        """, (details["plan_id"], details["period_start"], details["period_end"],
                              details["reports_used"], record["membership_id"]))

            # 外键检查存在性，这里补充检查记录间的用户归属一致性。
            invalid = connection.execute("""
                SELECT c.charge_id FROM charges c
                JOIN memberships m ON c.membership_id = m.membership_id
                WHERE c.user_id != m.user_id
                UNION ALL
                SELECT r.refund_id FROM refunds r
                JOIN charges c ON r.charge_id = c.charge_id
                WHERE r.user_id != c.user_id
            """).fetchall()
            if invalid:
                raise ValueError("模拟数据中的会员、扣费或退款用户归属不一致。")

            counts = {
                table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                for table in COLUMNS
            }
        return counts
    finally:
        connection.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--fixture", type=Path,
        default=PROJECT_ROOT / "evaluation" / "fixtures.json",
    )
    parser.add_argument(
        "--db", type=Path,
        default=PROJECT_ROOT / "runtime" / "integration.db",
    )
    args = parser.parse_args()
    try:
        with args.fixture.open(encoding="utf-8-sig") as file:
            fixture = json.load(file)
        counts = load_fixture(fixture, args.db)
    except (ValueError, KeyError) as error:
        parser.exit(1, f"导入失败：{error}\n")

    print("导入成功：", args.db.resolve())
    for table, count in counts.items():
        print(f"{table}: {count} 条")


if __name__ == "__main__":
    main()
