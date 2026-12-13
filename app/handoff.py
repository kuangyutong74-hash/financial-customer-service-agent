"""无法继续处理时整理可核验的交接信息，不创建工单。"""
import json
import re


def unresolved_summary(session, calls, error_code=None):
    latest_results = {}
    for index, call in enumerate(calls):
        request = call.get('request', {})
        tool = request.get('tool')
        # 规则检索按本轮最终检索结果判断恢复；具体业务查询必须绑定相同参数。
        binding = ('search_policy',) if tool == 'search_policy' else (tool, json.dumps(request.get('arguments', {}), sort_keys=True)) if tool else ('control', index)
        result = call.get('result', {})
        if tool == 'search_policy' and result.get('ok') and not result.get('data', {}).get('items'):
            continue  # 空检索不能证明原故障已恢复且已有可靠依据。
        latest_results[binding] = result
    failures = [result for result in latest_results.values() if result.get('code') not in (None, 'OK')]
    if (session.get('read_only_consultation') and not error_code
            and all(r.get('code') in ('BUSINESS_RULE_VIOLATION', 'ALREADY_EXISTS') for r in failures)):
        return None  # 资格咨询已得到明确结论，不属于尚未解决的办理请求。
    if session.get('current_intent') == 'out_of_scope':
        reason = '请求超出账本通的服务范围或办理权限。'
        pending = ['由相关业务机构核实该请求的业务条件和处理渠道。']
        next_step = '请通过相关机构官方应用或官网联系官方客服；涉及投资建议请咨询具备相应资格的专业人员。本平台不能代为转交外部机构。'
    elif error_code or any(r.get('code') == 'TOOL_UNAVAILABLE' for r in failures):
        reason = '模型或业务工具暂不可用，无法核实本次处理结果。'
        pending = ['恢复服务后核验当前业务状态；涉及办理时使用原请求和去重键核验，避免重复提交。']
        next_step = '可稍后重试；如需平台人工核查，请提出建工单请求。工具不可用时不能保证工单能创建。'
    elif failures:
        reason = failures[-1].get('message', failures[-1].get('reply', '当前条件不允许继续办理。'))
        pending = ['核对相关编号、记录归属和业务条件，明确用户希望处理的问题。']
        next_step = '请先核对信息；若仍有异议，可申请平台人工核查，经您确认后才创建工单。'
    elif session.get('current_intent') == 'clarify':
        reason = '必要信息不足或多个诉求的办理顺序不明确。'
        pending = ['请补充本轮回复中询问的必要信息，或明确优先办理事项；无需重复提供已核实信息。']
        next_step = '补充后继续处理；如仍无法说明，可提出人工核查需求。'
    else:
        return None
    facts = ['用户描述（未核实）：' + m['content'][:300] for m in session['messages']
             if m.get('role') == 'user' and not m.get('content', '').startswith('[程序事件]')][-3:]
    # 交接摘要不重复传播其他身份声明；原始用户文本仍保存在对话日志。
    facts = [re.sub(r'(?<![A-Za-z0-9])U\d+(?![A-Za-z0-9])',
                    lambda match: match[0] if match[0] == session['actor_id'] else '[其他身份声明，未采信]', item)
             for item in facts]
    for name, fact in session['known_facts'].items():
        if fact and fact.get('verified'):
            facts.append('工具已核实：' + name + '=' + str(fact['value']))
    for call in calls:
        if call.get('result', {}).get('ok') and call.get('request', {}).get('tool') in ('get_membership', 'list_charges', 'get_refund', 'get_ticket', 'get_entitlements'):
            facts.append('本轮工具查询：' + json.dumps(call['result']['data'], ensure_ascii=False))
    return {'reason': reason, 'known_facts': facts or ['暂无已核实业务信息。'],
            'pending_items': pending, 'next_step': next_step, 'ticket_id': None,
            'status': 'summary_only'}


def render_summary(summary):
    return '\n'.join([
        '处理说明与交接摘要（仅整理信息，不代表已创建工单或人工已接单）',
        '无法继续的原因：' + summary['reason'],
        '已知信息：\n' + '\n'.join('- ' + item for item in summary['known_facts']),
        '待办事项：\n' + '\n'.join('- ' + item for item in summary['pending_items']),
        '下一步：' + summary['next_step'],
    ])
