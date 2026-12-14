"""从已核实工具结果生成权益事实，避免把周期边界说成续期承诺。"""
import re
from datetime import datetime
from app.query_guards import refund_progress_question, summary_consultation, charge_detail_targets


def refund_missing_question(session, metadata):
    """按已声明字段生成澄清，不依赖模型草稿的问号、列表或措辞。"""
    if session.get('current_intent') != 'clarify':
        return None
    user_texts = [m['content'] for m in session['messages'] if m.get('role') == 'user']
    latest = user_texts[-1] if user_texts else ''
    if refund_progress_question(latest):
        return '请提供或确认要查询的退款编号，以核验已有申请的处理状态，不能猜测目标。' if not any(t['tool']=='get_refund' and t['record_id'] for t in session.get('query_plan', [])) else None
    if not re.search(r'退款|退钱|退掉', latest) or re.search(r'不要|先不|别|不想|撤回|如果|假如|[“”「」"]', latest):
        return None
    decision = next((m.get('validated_decision', m['decision']) for m in reversed(metadata) if 'decision' in m), {})
    targets = list(dict.fromkeys(re.findall(r'(?<![A-Za-z0-9_-])C\d+(?![A-Za-z0-9_-])', latest)))
    target = decision.get('charge_id', '')
    known = session.get('known_facts', {}).get('charge_id')
    target_known = len(targets) == 1 or bool(target and known and known.get('verified') and known['value'] == target)
    reason = decision.get('reason', '').strip()
    reason_known = bool(reason and any(reason in text for text in user_texts))
    missing = []
    if not target_known:
        missing.append('要退款的扣费编号（请从查询记录中选择具体一笔）')
    if not reason_known:
        missing.append('退款原因')
    return '请提供' + '和'.join(missing) + '；本轮尚未准备或提交退款申请。' if missing else None


def clarification_questions(reply):
    """只保留具体的信息请求，不把模型的账户断言重新混入确定性事实。"""
    parts = []
    for sentence in re.findall(r'[^。！？?\n]+(?:[。！？?]|$)', reply):
        sentence = sentence.strip(' -\t')
        information_request = sentence.endswith(('？', '?')) or re.match(r'请(?:提供|说明|确认|补充)', sentence)
        if (information_request and re.search(r'哪|什么|请提供|请说明|请确认|请补充|原因|顺序|优先', sentence)
                and not re.search(r'已经|已关闭|已提交|已退款|已到账|自动重置', sentence)):
            parts.append(sentence)
    return list(dict.fromkeys(parts))


def renewal_policy_reply(calls):
    """使用本轮真实检索原文解释影响，不靠硬编码业务结论。"""
    parts = []
    for call in calls:
        if call.get('request', {}).get('tool') != 'search_policy':
            continue
        result = call['result']
        if not result.get('ok'):
            continue
        for item in result.get('data', {}).get('items', []):
            if item.get('policy_id') not in ('MEM-01', 'MEM-CYCLE'):
                continue
            for sentence in re.split(r'(?<=。)', item['content']):
                if re.search(r'关闭自动续费|取消续费不会', sentence):
                    rendered = sentence + '[' + item['policy_id'] + ']'
                    if rendered not in parts:
                        parts.append(rendered)
    if parts:
        return '\n'.join(parts)
    failures = [c['result'].get('message', '规则查询失败') for c in calls
                if c.get('request', {}).get('tool') == 'search_policy' and not c['result'].get('ok')]
    if failures:
        return '规则查询失败：' + failures[-1] + '；尚未取得可靠依据，可稍后重试或申请人工核查。'
    return '本轮未取得可解释取消续费影响的规则依据，暂时无法核实；可稍后重试或申请人工核查。'


def complaint_policy_reply(calls):
    for call in reversed(calls):
        if call.get('request', {}).get('tool') == 'search_policy' and call['result'].get('ok'):
            for item in call['result'].get('data', {}).get('items', []):
                if item['policy_id'] == 'TKT-01':
                    return ('可以申请人工核查工单。告诉我要核查哪笔扣费或什么问题，'
                            '我会准备确认卡片，您点击确认后才会建单。[TKT-01]')
    return '本轮未取得投诉及人工核查流程的规则依据，暂时无法核实具体流程，可稍后重试；本轮未创建工单。'


def query_reply(call, user_message="", entitlement_fields=()):
    """逐项呈现工具已返回的事实；不同业务的状态含义分开。"""
    name, result = call['request']['tool'], call['result']
    if name == 'check_refund_eligibility':
        target = call['request']['arguments']['charge_id']
        reply = target + '退款资格：' + result['message']
        if result.get('code') == 'BUSINESS_RULE_VIOLATION':
            reply += '如有异议，可申请人工核查，经确认后才创建工单。'
        return reply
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
        descriptions = ({'open': '等待处理', 'processing': '处理中', 'closed': '已关闭'} if ticket else
                        {'submitted': '已提交，尚未到账', 'processing': '处理中，尚未确认到账', 'succeeded': '退款成功', 'rejected': '申请已拒绝'})
        status = data['status']
        identifier = data['ticket_id' if ticket else 'refund_id']
        description = descriptions.get(status, status)
        lines = [f"{labels[name]} {identifier} 目前{description}。"]
        if ticket and status == 'open' and re.search(r'接手|接单|受理|只提交', user_message):
            lines = ['工单已提交，目前还在等待人工接单。']
        show_all = not user_message or re.search(r'详情|详细|所有信息', user_message)
        field, label = ('summary', '核查主题') if ticket else ('charge_id', '关联扣费编号')
        wants_field = re.search(r'主题|事项|核查什么|查什么|查哪|查的什么|查的是哪|最初核查', user_message) if ticket else re.search(r'关联|对应|哪笔|那笔|扣费编号|跟.*有关', user_message)
        if data.get(field) and (show_all or wants_field):
            lines.append(label + '：' + str(data[field]).rstrip('。') + '。')
        if data.get('created_at') and (show_all or re.search(r'时间|什么时候|几点|哪天|何时', user_message)):
            lines.append('提交时间：' + charge_time(data['created_at']) + '。')
        return '\n'.join(lines)
    if name == 'get_entitlements':
        if entitlement_fields:
            facts = {
                'plan': f"你当前是{data['effective_plan_name']}。",
                'family_ledger': '当前权益包含家庭账本。' if '家庭账本' in data['features'] else '当前权益不包含家庭账本。',
                'report_quota': f"本期详细报告已用 {data['reports_used']} 次，剩余 {data['reports_remaining']} 次。",
                'cycle': f"登记周期为 {data['period_start']} 至 {data['period_end']}，不含结束时刻。",
                'renewal': '自动续费已开启。' if data['auto_renew'] else '自动续费已关闭。',
            }
            return ' '.join(facts[field] for field in dict.fromkeys(entitlement_fields))
        if '家庭账本' in user_message and not re.search(r'档|比较|价格|费用|多少钱|到期|什么时候', user_message):
            availability = '可以使用家庭账本' if '家庭账本' in data['features'] else '当前权益不包含家庭账本'
            reply = f"你当前是{data['effective_plan_name']}，{availability}。"
            if re.search(r'报告.{0,8}(?:剩|额度|次数|几次|几份)', user_message):
                reply += f"本期详细报告已用 {data['reports_used']} 次，剩余 {data['reports_remaining']} 次。"
            return reply
        asks_quota = re.search(r'(?:详细报告|报告).{0,8}(?:剩|几次|几份|额度)', user_message)
        asks_other = re.search(r'套餐|权益|周期|到期|重置|清零|家庭账本|月度汇总|功能|价格', user_message)
        if asks_quota and not asks_other and data['period_status'] == 'active':
            return f"本期详细报告已用 {data['reports_used']} 次，剩余 {data['reports_remaining']} 次。"
        return entitlement_reply(data)
    if name == 'get_membership':
        return f"会员 {data['membership_id']}：自动续费{'开启' if data['auto_renew'] else '关闭'}，费用 {data['fee_fen']/100:g} 元/周期。"
    if name == 'list_charges':
        statuses = {'paid': '已支付', 'refunded': '已退款'}
        targets = charge_detail_targets(user_message)
        if targets and not re.search(r'全部|所有|一共|总共|几笔|顺便查扣费|扣费列表', user_message):
            charges = {row['charge_id']: row for row in data['charges']}
            lines = []
            for target in targets:
                row = charges.get(target)
                if row is None:
                    lines.append(f'当前账户没有查到 {target} 这笔扣费。')
                    continue
                status = statuses.get(row['status'], row['status'])
                line = f"{target} 扣了 {row['amount_fen']/100:g} 元，状态为{status}。"
                if row['status'] == 'paid' and re.search(r'退|到账', user_message):
                    line += '这笔扣费还没有显示为已退款。'
                lines.append(line)
            return '\n'.join(lines)
        return (f"查到 {len(data['charges'])} 笔会员扣费。\n\n" + '\n'.join(
            f"- {row['charge_id']}：{row['amount_fen']/100:g} 元，时间 {charge_time(row['charged_at'])}，{statuses.get(row['status'], row['status'])}。"
            for row in data['charges']) if data['charges'] else '暂无扣费记录。')
    reply = '套餐比较：\n' + '\n'.join(
        f"- {plan['name']}：{plan['fee_fen']/100:g} 元/会员周期，详细报告 {plan['report_quota']} 次/周期；权益：{'、'.join(plan['features'])}。"
        for plan in data['plans'])
    basic = next((plan for plan in data['plans'] if plan['plan_id'] == 'basic'), None)
    if basic and basic['fee_fen'] == 0 and '月度收支汇总' in basic['features']:
        basic_reply = '只看月度收支汇总，免费基础版就够用。月度收支汇总不占用详细分析报告额度。'
        if summary_consultation(user_message) and not re.search(r'比较|对比|三档|各档|分别|差别|区别|价格|多少钱|高级|标准', user_message):
            return basic_reply if '够' in user_message else '基础版可以看月度收支汇总，也不占用详细报告次数。'
        reply += '\n' + basic_reply
    return reply


def confirmation_reply(result):
    if result.get('ok'):
        data = result.get('data') or {}
        if data.get('ticket_id') and data.get('status') == 'open':
            return f"已创建人工核查工单，目前等待处理。\n\n工单编号：{data['ticket_id']}。"
        if data.get('refund_id') and data.get('status') == 'submitted':
            return f"退款申请已提交，尚未到账。\n\n申请编号：{data['refund_id']}。"
    return result['message']


def charge_time(value):
    try:
        return datetime.fromisoformat(value).strftime('%Y-%m-%d %H:%M')
    except (TypeError, ValueError):
        return value


SCOPE_LIMITS = {
    'generate_report': '本系统无法实际生成报告；查询到额度不代表已经生成报告，也不会扣减次数。',
    'change_plan': '本系统暂不支持实际升级或降级套餐，只能查询和解释权益；如需平台人工核查，可提出工单申请并确认。',
    'external_business': '无法办理外部银行或贷款业务（包括还款、结清、开户、转账）；请通过相关机构官方应用或官网联系官方客服，本平台不能代为办理或转交。',
    'financial_advice': '不提供具体投资或保险产品推荐；请咨询具备相应资格的专业人员或相关机构官方客服。',
    'monthly_summary_data': '账本通基础版支持月度收支汇总，且不占用详细分析报告额度。但这个模拟账户没有个人记账流水，我没法计算你的实际收支。不能用会员扣费代替个人支出。',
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
