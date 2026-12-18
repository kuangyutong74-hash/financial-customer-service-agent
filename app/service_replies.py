"""从已核实工具结果生成权益事实，避免把周期边界说成续期承诺。"""
import re
import json
from datetime import datetime
from decimal import Decimal
from app.membership import load_plans
from app.query_guards import refund_progress_question, summary_consultation, charge_detail_targets, charge_total_question


def readable_time(value):
    try:
        moment = datetime.fromisoformat(value)
        text = moment.strftime('%Y年%m月%d日 %H:%M')
        if moment.second:
            text += moment.strftime(':%S')
        offset = moment.strftime('%z')
        return text + ('（UTC' + offset[:3] + ':' + offset[3:] + '）' if offset else '')
    except (TypeError, ValueError):
        return str(value)


def existing_refund_reply(data):
    statuses = {'submitted':'已提交，尚未确认到账', 'processing':'还在处理中，尚未确认到账', 'succeeded':'已退款成功'}
    return (f"{data['charge_id']} 已有退款申请 {data['refund_id']}，"
            + statuses.get(data['status'],'状态需要进一步核实') + '，不能重复申请。')


def requested_plan_features(question):
    catalog_features = dict.fromkeys(feature for plan in load_plans() for feature in plan['features'])
    feature_aliases = {'账单导出': ('导出账单', '导出')}
    requested_features = [
        feature for feature in catalog_features
        if any(name in question for name in (feature, *feature_aliases.get(feature, ())))
    ]
    return requested_features


def registered_period_question(question):
    """已登记周期的生效咨询，不承接实际办理请求。"""
    return bool(re.search(r'周期|登记|记录|开始时间|一月一[号日]|1月1[号日]', question)
                and re.search(r'生效|自动.{0,6}(?:扣|开通)|自动续费.{0,8}(?:区别|关系)|区别.{0,8}自动续费', question)
                and not re.search(r'帮我|替我|为我|请.{0,4}(?:办理|提交|创建)|退款|工单|人工', question))


def focused_report_reply(calls, question, limits,summary_intent=None):
    """报告单一话题的能力边界与额度；混合业务仍走逐项覆盖。"""
    ent=next((c['result']['data'] for c in reversed(calls) if c.get('request',{}).get('tool')=='get_entitlements' and c.get('result',{}).get('ok')),None)
    if (ent and ent['period_status'] == 'expired' and not limits
            and re.search(r'以前|之前|历史|上期|那期|旧周期', question)
            and re.search(r'什么时候|何时|哪天|具体时间', question)
            and re.search(r'结束|到期', question)
            and all(call.get('request', {}).get('tool') in ('get_entitlements', 'get_membership', 'list_plans', 'search_policy') for call in calls)):
        return (
            f"已登记的{ent['plan_name']}周期在 {readable_time(ent['period_end'])} 结束，"
            f"结束时刻不计入该周期。你现在生效的是{ent['effective_plan_name']}。"
        )
    if (ent and ent['period_status'] == 'expired' and not limits
            and re.search(r'历史|旧周期|旧套餐|上期|那期|一档的周期', question)
            and all(call.get('request', {}).get('tool') in ('get_entitlements', 'get_membership', 'list_plans', 'search_policy') for call in calls)):
        end = readable_time(ent['period_end'])
        if re.search(r'哪(?:一|个)?档|什么套餐', question):
            return f"那段登记周期属于{ent['plan_name']}，在 {end} 结束。"
        features = requested_plan_features(question)
        answers = []
        if re.search(r'额度|报告|次数', question) and re.search(r'剩|未用|没用完', question):
            answers.append(f"旧周期在 {end} 结束，剩余额度已失效。目前报告可用 {ent['reports_remaining']} 次。")
        if features and (answers or re.search(r'零点|0点|结束时刻|到期', question)):
            answers.append('旧套餐的权益在结束时刻失效。')
            answers.extend(
                f"{feature}可按当前权益使用。" if feature in ent['features']
                else f"当前权益不包含{feature}。"
                for feature in features
            )
        if answers:
            return ''.join(answers)
    asks_quota_reset = (
        re.search(r'额度|报告|次数|几次|[这那]?[一二两三四五六七八九十0-9]+次', question)
        and re.search(r'清零|刷新|重置|补满|补上|恢复|重新.{0,4}(?:给|发)|自动.{0,4}(?:给|发)', question)
    )
    if ent and asks_quota_reset and not limits and all(
        call.get('request', {}).get('tool') in ('get_entitlements', 'get_membership', 'list_plans', 'search_policy')
        for call in calls
    ):
        reply = '只要仍在同一会员周期内，额度就不会因为换了一天或跨月而清零或补满。'
        if ent['period_status'] == 'active':
            reply += '本期到 ' + readable_time(ent['period_end']) + f" 结束，目前还剩 {ent['reports_remaining']} 次。"
        features = requested_plan_features(question)
        if features:
            date_match = re.search(r'(?:(\d{4})\s*年\s*)?(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]', question)
            if date_match and ent.get('checked_at'):
                checked = datetime.fromisoformat(ent['checked_at'])
                year, month, day = date_match.groups()
                start, end = (datetime.fromisoformat(ent[field]) for field in ('period_start', 'period_end'))
                try:
                    target = checked.replace(year=int(year or checked.year), month=int(month), day=int(day),
                                             hour=0, minute=0, second=0, microsecond=0)
                    if not year and target.date() < checked.date():
                        target = target.replace(year=target.year + 1)
                except ValueError:
                    return None
                if not start <= target < end:
                    return reply + '所问日期不在本期内，届时的权益和额度要按实际生效的套餐查询。'
                reply += f'{target.month} 月 {target.day} 日零点仍在同一会员周期内，适用本期权益。'
            else:
                reply += '如果所问日期仍在本期内，当日适用本期权益。'

            reply += ''.join(
                f"{feature}可以使用。" if feature in ent['features'] else f"本期权益不包含{feature}。"
                for feature in features
            )
        return reply + '新周期生效后，才适用该周期对应的报告额度。'
    if (ent and ent['period_status'] == 'future' and not limits
            and re.search(r'额度|次数|几次|[0-9]+\s*次|[一两]次', question)
            and re.search(r'生效|开始|下期|下一期|未来|提前', question)
            and (not re.search(r'扣费|扣钱|扣.{0,6}钱|收费|付款|付.{0,8}(?:费|钱)', question) or re.search(r'额度|报告', question))
            and 'recorded_period_reports_remaining' in ent
            and all(call.get('request', {}).get('tool') in ('get_entitlements', 'get_membership', 'list_plans', 'search_policy') for call in calls)):
        start = readable_time(ent['period_start'])
        return (
            f"现在生效的是{ent['effective_plan_name']}，详细报告剩余 {ent['reports_remaining']} 次。"
            f"已登记的{ent['plan_name']}周期从 {start} 开始。"
            f"按目前的登记记录，该周期额度为 {ent['recorded_period_report_quota']} 次，"
            f"预置用量为 {ent['recorded_period_reports_used']} 次，生效后可用 {ent['recorded_period_reports_remaining']} 次。"
            "这些额度在该周期开始前不可使用。"
            + ("已登记周期的生效本身不会触发扣费。"
               if re.search(r'扣费|扣钱|扣.{0,6}钱|收费|付款|付.{0,8}(?:费|钱)', question) else "")
        )
    if (ent and ent['period_status']=='future' and not limits and (registered_period_question(question)
            or (re.search(r'开始|生效', question) and re.search(r'扣.{0,6}(?:钱|费)|付.{0,8}(?:费|钱)|收费', question)))
            and all(c.get('request',{}).get('tool') in ('get_entitlements','get_membership','list_plans','search_policy') for c in calls)):
        return ('已登记权益会按时间生效，不会因此自动扣钱。只要这条记录不变，从 '+readable_time(ent['period_start'])+' 起，到 '+readable_time(ent['period_end'])
                +' 前，查询会按记录生效为'+ent['plan_name']+'权益；这不依赖自动续费开关，也不会触发扣费。'
                +'目前周期尚未开始，仍是'+ent['effective_plan_name']+'权益。\n\n'
                +'已登记周期是按时间计算已有权益；自动续费是另行扣费并续接新周期。当前自动续费'
                +('开启' if ent['auto_renew'] else '关闭')+'，本演示系统不会执行自动扣费或创建新的会员周期。')
    if any(c.get('request',{}).get('tool') not in ('get_entitlements','get_membership','list_plans','search_policy') for c in calls):
        return None
    ent=next((c['result']['data'] for c in reversed(calls) if c.get('request',{}).get('tool')=='get_entitlements' and c.get('result',{}).get('ok')),None)
    if (ent and ent['period_status'] == 'expired'
            and re.search(r'额度|次数|[一二两三四五六七八九十0-9]+次', question)
            and re.search(r'还给|返还|恢复|补回', question)
            and not re.search(r'帮我|替我|为我|请.{0,4}(?:办理|提交)', question)):
        end = readable_time(ent['period_end'])
        return f"旧周期在 {end} 结束，剩余报告额度随周期失效。跨月不会返还旧额度，目前可用 {ent['reports_remaining']} 次。"
    if set(limits)=={'renew_membership'} and ent:
        return ('当前系统不能实际续期或恢复付费会员，用户同意也不会直接扣费或开通。你当前生效的是'+ent['effective_plan_name']+'。'
                + ('原'+ent['plan_name']+'周期已结束。' if ent['period_status']=='expired' else '')+'这次没有改变会员状态。')
    if set(limits)-{'generate_report'}:
        return None
    if not limits and ent and not re.search(r'比较|对比|升级|价格', question):
        requested_features = requested_plan_features(question)
        asks_renewal = bool(re.search(r'续费', question) and re.search(r'状态|开没开|开着|开启|关闭', question))
        if (requested_features and re.search(r'结束后|到期后', question)
                and re.search(r'没有.{0,6}新周期|没有.{0,6}续期|没有.{0,6}新.{0,4}会员周期', question)
                and not asks_renewal and not re.search(r'报告.{0,8}(?:剩|额度|次数)', question)):
            basic = next(plan for plan in load_plans() if plan['plan_id'] == 'basic')
            answers = [
                f"{feature}可以使用。" if feature in basic['features'] else f"基础版权益不包含{feature}。"
                for feature in requested_features
            ]
            return '本期结束后如果没有新的有效周期，按基础版权益使用。' + ''.join(answers)
        if len(requested_features) > 1 or (requested_features and asks_renewal):
            answers = [
                f"{feature}：当前可以使用。" if feature in ent['features'] else f"{feature}：当前权益不包含。"
                for feature in requested_features
            ]
            if '月度收支汇总' in requested_features and '月度收支汇总' in ent['features']:
                answers.append('月度收支汇总不占用详细分析报告次数。')
            if re.search(r'报告.*(?:剩|额度|次数)', question):
                answers.append(f"本期详细报告剩余 {ent['reports_remaining']} 次。")
            if asks_renewal:
                answers.append('自动续费已' + ('开启' if ent['auto_renew'] else '关闭') + '。')
            return '你当前生效的是' + ent['effective_plan_name'] + '。' + ''.join(answers)
    summary_quota=bool(re.search(r'收支|汇总',question) and re.search(r'扣.{0,8}(?:次数|额度)|占用|消耗',question))
    if summary_quota and ent and '月度收支汇总' in ent.get('features',[]):
        return '不会，月度收支汇总不占用详细分析报告额度。'+f"你的详细报告当前剩余 {ent['reports_remaining']} 次。"
    if (summary_intent=='feature_question' and not limits and ent and '月度收支汇总' in ent.get('features',[])
            and not re.search(r'比较|对比|区别|收费|付费|免费|够用|套餐|续费|续订|价格|买|购买|需要',question)):
        return '月度收支汇总这项权益仍可用，不占用详细分析报告次数。'+('详细报告额度用完不会影响它。' if ent['period_status']=='active' and ent['report_quota']>0 and ent['reports_remaining']==0 else '')
    if 'generate_report' in limits:
        return '当前演示系统无法实际生成报告，因此这次没有生成，也没有扣减次数。'+(f"你当前剩余 {ent['reports_remaining']} 次。" if ent else '')
    return None


def compact_verified_reply(calls, question):
    """表达连续失败时按工具类型压缩事实，不再复制完整权益模板。"""
    parts=[]
    for call in calls:
        name=call.get('request',{}).get('tool')
        result=call.get('result',{})
        if not result.get('ok'):
            continue
        data=result.get('data') or {}
        if name=='get_entitlements':
            if data['period_status']=='active':
                text='当前会员权益仍有效，可用到 '+readable_time(data['period_end'])+' 前；关闭自动续费不影响本周期权益。'
            elif data['period_status']=='future':
                text='登记的会员周期尚未开始，目前按基础版权益使用。'
            else:
                text='登记的会员周期于 '+readable_time(data['period_end'])+' 结束，目前按基础版权益使用。'
            text+=f" 详细报告当前剩余 {data['reports_remaining']} 次。"
        else:
            text=query_reply(call,question)
        if name=='get_ticket' and re.search(r'重新说明|从头说|还要.*补充|需要.*重说',question):
            text='不必从头重复工单已记录的内容，它们已保存在模拟工单中可供核查；尚未记录的新信息仍需补充。\n\n'+(text or '')
        if text and text not in parts:
            parts.append(text)
    return '\n\n'.join(parts) or None


def refund_conversation_reply(calls, message, previous_reply=''):
    """把逐笔真实校验结果组织成回答，不再逐条重复标签和操作免责声明。"""
    checks = [c for c in calls if c.get('request', {}).get('tool') == 'check_refund_eligibility']
    eligible = [c['request']['arguments']['charge_id'] for c in checks if c['result'].get('ok')]
    parts = []
    if eligible:
        ids = '、'.join(eligible)
        if len(checks) > 1:
            parts.append(('这两笔里，' if len(checks) == 2 else '这几笔里，') + '**' + ids + ' 可以申请重复扣费退款**。')
        elif re.search(r'后一笔|第二笔|后面那笔', message):
            parts.append('可以，后一笔是 **' + ids + '**，目前符合重复扣费退款的申请条件。')
        else:
            parts.append('查过了，**' + ids + ' 目前可以申请重复扣费退款**。')
    for call in checks:
        result = call['result']
        if result.get('ok'):
            continue
        target = call['request']['arguments']['charge_id']
        if result.get('code') == 'BUSINESS_RULE_VIOLATION' and '同日最早' in result['message']:
            parts.append(target + ' 是同日最早的一笔已支付扣费，按规则不能作为重复扣费自动退款。'
                         '如果你对这笔扣费也有异议，可以申请人工核查，创建工单前仍需你确认。[REF-01]')
        else:
            parts.append(existing_refund_reply(result['data']) if result.get('code')=='ALREADY_EXISTS' and result.get('data') else target + '：' + result['message'])
    if re.search(r'不要办理|暂不办理|暂时不要办理|只查|先不办理', message):
        if '只查询，不会提交申请' not in previous_reply:
            parts.append('你说先不办理，我这边只查询，不会提交申请。')
    elif eligible:
        parts.append('如果你决定申请，我会先给你核对办理内容，确认后才提交。')
    return '\n\n'.join(parts)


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
                    return ('你可以在这里申请人工核查。告诉我希望核查的扣费或问题，我会整理成工单内容供你核对；'
                            '只有你点击确认后才会创建工单。现在只是咨询，不会自动建单，也不代表人工已接单。[TKT-01]')
    return '本轮未取得投诉及人工核查流程的规则依据，暂时无法核实具体流程，可稍后重试；本轮未创建工单。'


def query_reply(call, message='', saved_details=False, entitlement_fields=()):
    user_message = message
    """逐项呈现工具已返回的事实；不同业务的状态含义分开。"""
    name, result = call['request']['tool'], call['result']
    if name in ('list_refunds','list_tickets'):
        refund=name=='list_refunds';label='退款申请' if refund else '人工工单'
        if not result.get('ok'): return label+'历史暂时查询失败，不能判断数量或状态，请稍后重试。'
        data=result['data'];total=data['total_count']
        lines=[f"当前账户共有 {total} {'笔' if refund else '个'}{label}。"]
        if total==0: return lines[0]
        statuses=({'submitted':'已提交，尚未确认到账','processing':'退款处理中，尚未确认到账','succeeded':'退款成功','rejected':'退款已拒绝'} if refund else {'open':'等待处理，尚未确认人工接单','processing':'工单处理中，尚未确认问题已解决','closed':'已关闭，以处理记录为准'})
        for row in data['items']:
            lines.append('- '+row['refund_id' if refund else 'ticket_id']+'：'+statuses.get(row['status'],'状态需进一步核实')+'；'+('关联扣费 '+row['charge_id'] if refund else '核查事项：'+row['summary'])+'。')
        if total>len(data['items']): lines.append(f"这里只展示最近 {len(data['items'])} 条，上面的总数为全部记录数。")
        if total>1 and not re.search(r'几个|多少',message): lines.append('你想继续查看哪一条？可以指定编号或核查事项。')
        return '\n'.join(lines)
    if name == 'get_session_operations':
        if not result.get('ok'):
            return '我暂时没能核实这段对话的办理记录，不能确认是否提交，请稍后再查。'
        refunds = [r for r in result['data']['operations'] if r['tool']=='submit_refund' and r['result'].get('ok')]
        if not refunds:
            return '对，这段对话里还没有提交退款申请。之前只是查询条件，不代表已经申请；账户其他历史申请的进度需要另查。'
        return '这段对话已经提交过退款申请，提交不代表到账：' + '；'.join(r['result'].get('message', '已提交') for r in refunds)
    if name == 'check_refund_eligibility':
        target = call['request']['arguments']['charge_id']
        if result.get('code') == 'ALREADY_EXISTS' and result.get('data'):
            return existing_refund_reply(result['data'])
        if result.get('ok'):
            return '**' + target + '：可以申请重复扣费退款。**'
        label = ('符合重复扣费退款的申请条件' if result.get('ok') else
                 '目前不符合自动退款条件' if result.get('code') == 'BUSINESS_RULE_VIOLATION' else
                 '已有退款申请' if result.get('code') == 'ALREADY_EXISTS' else '暂时无法核实退款资格')
        reply = '**' + target + '：' + label + '。**\n' + result['message']
        if result.get('code') == 'BUSINESS_RULE_VIOLATION' and '人工核查' not in reply:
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
        descriptions = ({'open': '等待处理，不代表人工已接单', 'processing': '工单处理中，尚未确认问题已解决', 'closed': '工单已关闭，以处理记录为准'} if ticket else
                        {'submitted': '已提交，尚未确认到账', 'processing': '退款处理中，尚未确认到账', 'succeeded': '退款成功', 'rejected': '退款申请已拒绝'})
        status = data['status']
        identifier = data['ticket_id' if ticket else 'refund_id']
        if not ticket and data.get('charge_id') and re.search(r'对应|关联|哪.{0,3}扣费', message) and not re.search(r'状态|进度|到账|详情|时间',message):
            return f"这笔退款申请 {identifier} 对应的是扣费 {data['charge_id']}。"
        lines = [f"{'工单' if ticket else '退款申请'} {identifier}：{descriptions.get(status, '具体状态需要进一步核实')}。"]
        if ticket and status == 'open' and re.search(r'接手|接单|受理|只提交', message):
            lines = ['工单已提交，目前等待处理，尚未确认人工接单。']
        field, label = ('summary', '核查主题') if ticket else ('charge_id', '关联扣费编号')
        show_field = (not ticket or not message or saved_details
                      or re.search(r'主题|事项|核查什么|查什么|查哪|查的什么|查的是哪|最初核查|分别|什么事|详情|详细|所有信息|记录|关联|已知信息|交接内容', message))
        if data.get(field) and show_field:
            lines.append(('核查的是：' if ticket else '对应扣费：') + str(data[field]) + '。')
        if ticket and (saved_details or re.search(r'记录了什么|记录.{0,5}哪些|关联|已知信息|交接内容',message)):
            saved=[]
            for key,label in [('known_facts','已保存信息'),('pending_items','待核查事项')]:
                values=data.get(key,[])
                if isinstance(values,str):
                    try: values=json.loads(values)
                    except ValueError: values=[values]
                if values:
                    lines.append(label+'：'+'；'.join(str(v) for v in values)+'。')
                    saved.extend(str(v) for v in values)
            if not re.search(r'(?<![A-Za-z0-9_-])[CR]\d+',str(data.get('summary',''))+' '.join(saved)):
                lines.append('原工单未记录具体扣费或退款编号；当前聊天查到的关联不代表已写入工单。')
        if data.get('created_at'):
            if re.search(r'时间|何时|什么时候|哪天|详情|详细',message):
                lines.append('创建时间：' + readable_time(data['created_at']) + '。')
        return '\n'.join(lines)
    if name == 'get_entitlements':
        if entitlement_fields:
            facts = {
                'plan': f"你当前是{data['effective_plan_name']}。",
                'family_ledger': '当前权益包含家庭账本。' if '家庭账本' in data['features'] else '当前权益不包含家庭账本。',
                'report_quota': (f"本期详细报告剩余 {data['reports_remaining']} 次。"
                                 if re.search(r'只(?:说|答|告诉)', user_message) and not re.search(r'已用|用[了过]|总额度', user_message)
                                 else f"本期详细报告已用 {data['reports_used']} 次，剩余 {data['reports_remaining']} 次。"),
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
        return f"你的自动续费{'开启' if data['auto_renew'] else '关闭'}，会员费为 {data['fee_fen']/100:g} 元/周期。"
    if name == 'list_charges':
        statuses = {'paid': '已支付', 'refunded': '已退款'}
        targets = charge_detail_targets(user_message)
        if charge_total_question(user_message):
            requested = [row for row in data['charges'] if not targets or row['charge_id'] in targets]
            if targets and len(requested) != len(targets):
                return '当前账户未查到全部指定扣费，无法核对合计。'
            total = sum(row['amount_fen'] for row in requested)
            return f'{Decimal(total)/100:f} 元。'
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
                if row['status'] == 'paid' and re.search(r'已经退|退了|退过|退款状态|到账', user_message):
                    line += '这笔扣费还没有显示为已退款。'
                lines.append(line)
            return '\n'.join(lines)
        return (f"查到 {len(data['charges'])} 笔会员扣费。\n\n" + '\n'.join(
            f"- {row['charge_id']}：{row['amount_fen']/100:g} 元，时间 {readable_time(row['charged_at'])}，{statuses.get(row['status'], row['status'])}。"
            for row in data['charges']) if data['charges'] else '暂无扣费记录。')
    reply = '套餐比较：\n' + '\n'.join(
        f"- {plan['name']}：{plan['fee_fen']/100:g} 元/会员周期，详细报告 {plan['report_quota']} 次/周期；权益：{'、'.join(plan['features'])}。"
        for plan in data['plans'])
    if '家庭账本' in message and not re.search(r'比较|对比|区别|所有|各个|每个',message):
        matching = [plan for plan in data['plans'] if '家庭账本' in plan['features']]
        if matching:
            return '家庭账本属于' + '、'.join(plan['name'] for plan in matching) + '权益。' + '、'.join(f"{plan['fee_fen']/100:g} 元/会员周期" for plan in matching) + '；基础版和标准会员不包含这项功能。'
    basic = next((plan for plan in data['plans'] if plan['plan_id'] == 'basic'), None)
    if basic and basic['fee_fen'] == 0 and '月度收支汇总' in basic['features']:
        if summary_consultation(message) and not re.search(r'比较|对比|区别|所有|各个|每个', message):
            return '只看月度收支汇总，免费基础版就够用了，不需要继续买付费会员。月度收支汇总不占用详细分析报告额度。'
        reply += '\n如果只需要月度收支汇总，免费基础版就够用，无需购买付费会员；月度收支汇总不占用详细分析报告额度。'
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
    'renew_membership': '当前系统不能实际续期或恢复付费会员，也不会直接扣费开通；用户同意不代表已经恢复，当前权益以查询结果为准。',
    'opening_source': '现有会员和扣费记录未提供开通设备、开通来源或操作方式，无法据此核实；可整理已知记录与待核查事项，经确认后创建模拟人工工单。',
    'enable_renewal': '当前系统不支持开启自动续费，不能准备或执行开启操作；支持查询续费状态，以及经确认关闭自动续费。',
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
