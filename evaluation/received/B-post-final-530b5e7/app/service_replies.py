"""从已核实工具结果生成权益事实，避免把周期边界说成续期承诺。"""


def entitlement_reply(data):
    lines = [
        f"记录套餐：{data['plan_name']}，费用 {data['fee_fen'] / 100:g} 元/会员周期。",
        f"当前生效权益：{data['effective_plan_name']}。",
        f"记录周期：{data['period_start']} 至 {data['period_end']}（结束时刻不包含在内）。",
        f"当前详细报告额度 {data['report_quota']} 次，已用 {data['reports_used']} 次，剩余 {data['reports_remaining']} 次。",
        "当前功能：" + "、".join(data['features']) + "。",
    ]
    if data['period_status'] == 'future':
        lines.append(f"未来周期尚未开始，当前仅享基础版权益。该未来周期登记的预置用量为 {data['recorded_period_reports_used']} 次，不代表历史实际使用，也不计入当前有效用量；登记数据保留。")
    elif data['period_status'] == 'expired':
        lines.append(f"记录周期已结束；该周期历史已用 {data['recorded_period_reports_used']} 次，记录保留。")
    lines += [
        "自动续费当前" + ("开启" if data['auto_renew'] else "关闭") + "。",
        "周期结束时间仅为边界；只有存在新的有效会员周期，才适用对应的新周期额度。本系统不会自动续期、扣费或重置记录。",
        "基础版免费，支持月度收支汇总；月度收支汇总不占用详细分析报告额度，仅需要汇总无需购买付费会员。家庭账本属于高级会员权益。",
        "本系统可查询和解释权益，暂不支持实际升级、降级或生成报告；如需人工核查，可提出建工单并确认。",
        "依据：" + " ".join('[' + item + ']' for item in data['policy_refs']),
    ]
    return "\n".join(lines)
