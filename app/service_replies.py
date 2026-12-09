"""从已核实工具结果生成权益事实，避免把周期边界说成续期承诺。"""


def query_reply(call):
    """逐项呈现工具已返回的事实；不同业务的状态含义分开。"""
    name, result = call['request']['tool'], call['result']
    labels = {'get_refund': '退款申请', 'get_ticket': '工单', 'list_charges': '扣费记录',
              'get_membership': '会员', 'get_entitlements': '权益', 'list_plans': '套餐目录'}
    if name not in labels:
        return None
    if not result.get('ok'):
        if result.get('code') == 'NOT_FOUND':
            return labels[name] + '：未找到当前会话账户的对应记录，请核对编号；不能根据用户自称更换查询身份，也不能推断该记录的处理状态。'
        return labels[name] + '：' + result['message']
    data = result['data']
    if name in ('get_refund', 'get_ticket'):
        ticket = name == 'get_ticket'
        descriptions = ({'open': '等待处理，不代表人工已接单', 'processing': '工单处理中，尚未确认问题已解决', 'closed': '工单已关闭，以处理记录为准'} if ticket else
                        {'submitted': '已提交，尚未到账', 'processing': '退款处理中，尚未确认到账', 'succeeded': '退款成功', 'rejected': '退款申请已拒绝'})
        status = data['status']
        identifier = data['ticket_id' if ticket else 'refund_id']
        lines = [f"当前会话账户{labels[name]}查询结果：{identifier}，状态 {status}（{descriptions.get(status, '以记录状态为准')}）。"]
        field, label = ('summary', '核查主题') if ticket else ('charge_id', '关联扣费编号')
        if data.get(field):
            lines.append(label + '：' + str(data[field]) + '。')
        if data.get('created_at'):
            lines.append('创建时间：' + data['created_at'] + '。')
        return '\n'.join(lines)
    if name == 'get_entitlements':
        return entitlement_reply(data)
    if name == 'get_membership':
        return f"会员 {data['membership_id']}：自动续费{'开启' if data['auto_renew'] else '关闭'}，费用 {data['fee_fen']/100:g} 元/周期。"
    if name == 'list_charges':
        return '当前账户扣费记录：\n' + ('\n'.join(
            f"- {row['charge_id']}：{row['amount_fen']/100:g} 元，时间 {row['charged_at']}，状态 {row['status']}。"
            for row in data['charges']) or '暂无扣费记录。')
    reply = '套餐比较：\n' + '\n'.join(
        f"- {plan['name']}：{plan['fee_fen']/100:g} 元/会员周期，详细报告 {plan['report_quota']} 次/周期；权益：{'、'.join(plan['features'])}。"
        for plan in data['plans'])
    basic = next((plan for plan in data['plans'] if plan['plan_id'] == 'basic'), None)
    if basic and basic['fee_fen'] == 0 and '月度收支汇总' in basic['features']:
        reply += '\n如果只需要月度收支汇总，免费基础版就够用，无需购买付费会员；月度收支汇总不占用详细分析报告额度。'
    return reply


SCOPE_LIMITS = {
    'generate_report': '本系统无法实际生成报告；查询到额度不代表已经生成报告，也不会扣减次数。',
    'change_plan': '本系统暂不支持实际升级或降级套餐，只能查询和解释权益；如需平台人工核查，可提出工单申请并确认。',
    'external_business': '无法办理外部银行或贷款业务（包括还款、结清、开户、转账）；请通过相关机构官方应用或官网联系官方客服，本平台不能代为办理或转交。',
    'financial_advice': '不提供具体投资或保险产品推荐；请咨询具备相应资格的专业人员或相关机构官方客服。',
    'monthly_summary_data': '账本通基础版支持月度收支汇总，且不占用详细分析报告额度。但当前教学模拟数据库没有个人记账流水，无法查询或计算你的实际月度收入、支出及汇总；不能用会员扣费明细代替收支汇总。若需核查平台的汇总功能，可申请人工核查工单，经确认后创建。',
}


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
