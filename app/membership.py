"""账本通套餐与会员权益，只读计算，不生成报告或模拟扣费。"""

import json
from datetime import datetime, timedelta, timezone

from app.db import PROJECT_ROOT, get_connection


CHINA_TZ = timezone(timedelta(hours=8))
PLAN_PATH = PROJECT_ROOT / "evaluation" / "plans.json"
DEFAULT_PERIOD_START = "2026-12-01T00:00:00+08:00"
DEFAULT_PERIOD_END = "2027-01-01T00:00:00+08:00"


def load_plans():
    plans = json.loads(PLAN_PATH.read_text(encoding="utf-8-sig"))
    if {plan["plan_id"] for plan in plans} != {"basic", "standard", "premium"}:
        raise ValueError("套餐目录不完整")
    return plans


def membership_defaults(record):
    """兼容 v1 fixture；新字段可显式提供，错误配置拒绝导入。"""
    plans = {plan["plan_id"]: plan for plan in load_plans()}
    by_price = {plan["fee_fen"]: plan["plan_id"] for plan in plans.values()}
    plan_id = record.get("plan_id", by_price.get(record["fee_fen"]))
    if plan_id not in plans or plans[plan_id]["fee_fen"] != record["fee_fen"]:
        raise ValueError("会员套餐与费用不一致")
    start = record.get("period_start", DEFAULT_PERIOD_START)
    end = record.get("period_end", DEFAULT_PERIOD_END)
    start_time, end_time = datetime.fromisoformat(start), datetime.fromisoformat(end)
    if start_time.utcoffset() is None or end_time.utcoffset() is None or start_time >= end_time:
        raise ValueError("会员周期必须带时区且开始时间早于结束时间")
    used = record.get("reports_used", 0)
    if isinstance(used, bool) or not isinstance(used, int) or not 0 <= used <= plans[plan_id]["report_quota"]:
        raise ValueError("已用报告次数超出套餐额度或类型错误")
    if plan_id == "basic" and record["auto_renew"]:
        raise ValueError("免费基础版不能开启付费自动续费")
    return {"plan_id": plan_id, "period_start": start, "period_end": end, "reports_used": used}


def query_entitlements(actor_id, db_path=None, current_time=None):
    connection = get_connection(db_path)
    try:
        connection.execute("PRAGMA query_only = ON")
        row = connection.execute("SELECT * FROM memberships WHERE user_id = ?", (actor_id,)).fetchone()
    finally:
        connection.close()
    if row is None:
        return None
    plans = {plan["plan_id"]: plan for plan in load_plans()}
    stored_plan = plans[row["plan_id"]]
    moment = current_time or datetime.now(CHINA_TZ)
    if moment.utcoffset() is None:
        raise ValueError("查询时间必须带时区")
    start, end = datetime.fromisoformat(row["period_start"]), datetime.fromisoformat(row["period_end"])
    period_status = "future" if moment < start else ("expired" if moment >= end else "active")
    active = period_status == "active"
    effective_plan = stored_plan if active else plans["basic"]
    used = row["reports_used"] if active else 0
    quota = effective_plan["report_quota"]
    return {
        "membership_id": row["membership_id"], "plan_id": row["plan_id"],
        "plan_name": stored_plan["name"], "fee_fen": row["fee_fen"],
        "effective_plan_id": effective_plan["plan_id"], "effective_plan_name": effective_plan["name"],
        "period_start": row["period_start"], "period_end": row["period_end"],
        "period_active": active, "auto_renew": bool(row["auto_renew"]),
        "period_status": period_status,
        "activation_rule": "已有周期按 period_start <= 查询时间 < period_end 生效，不依赖 auto_renew；查询不扣费、不创建新周期。",
        "recorded_usage_kind": "preset" if period_status == "future" else "actual",
        "features": effective_plan["features"], "report_quota": quota,
        "reports_used": used, "reports_remaining": max(0, quota - used),
        "recorded_period_reports_used": row["reports_used"],
        "recorded_period_report_quota": stored_plan["report_quota"],
        "recorded_period_reports_remaining": max(0, stored_plan["report_quota"] - row["reports_used"]),
        "next_reset_at": row["period_end"] if active and quota else None,
        "renewal_required_for_next_quota": True,
        "checked_at": moment.isoformat(),
        "policy_refs": [effective_plan["policy_id"], "MEM-CYCLE"],
    }
