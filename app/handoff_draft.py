"""有来源的交接草稿：用户陈述与账户记录分开，期望结果不作为必填项。"""
import re
from datetime import datetime
from app.query_guards import refund_question_targets
from app.service_replies import readable_time


def requests_separate_refund(message):
    """独立退款办理交回业务路由；工单的退款诉求仍属于交接内容。"""
    if re.search(r'工单|人工|核查|期望|希望|诉求|补充|写入|记入|记录|[“”「」"]', message):
        return False
    if re.search(r'不要|不用|别申请|不申请|先不|暂不', message):
        return False
    return bool(re.search(r'(?:申请|办理|提交).{0,10}退款|退款.{0,10}(?:申请|办理|提交)', message))


def requests_handoff_draft(message):
    """识别明确的整理指令和承接准备；只负责进入提取，不授予提交权限。"""
    if re.search(r'不要整理|不用整理|无需整理|别整理|不必整理|[“”「」"]', message):
        return False
    preview = (re.search(r'人工|交接|工单|已知信息|待查事项|待核查事项|核查信息', message)
               and re.search(r'给我看看|先.{0,15}(?:看|整理)|暂时别提交|暂不提交|整理.{0,15}(?:信息|事项)', message))
    prepare_previous = (re.search(r'刚才|之前|上述|先前', message)
                        and re.search(r'准备.{0,12}(?:核查申请|工单|人工核查申请)', message))
    return bool(preview or prepare_previous)


def positive_ids(text):
    result=[]
    for match in re.finditer(r'(?<![A-Za-z0-9_-])C\d+(?![A-Za-z0-9_-])',text):
        if re.search(r'不是\s*$|不涉及\s*$|排除\s*$',text[max(0,match.start()-8):match.start()]):
            continue
        if re.match(r'\s*(?:不涉及|不用查|不要查)',text[match.end():]):
            continue
        result.append(match[0])
    return list(dict.fromkeys(result))


def clock_targets(text,charges):
    digits={'零':0,'〇':0,'一':1,'二':2,'两':2,'三':3,'四':4,'五':5,'六':6,'七':7,'八':8,'九':9}
    def number(value):
        if value.isdigit(): return int(value)
        if '十' in value:
            left,right=value.split('十',1)
            return (digits.get(left,1) if left else 1)*10+digits.get(right,0)
        return digits.get(value,-1)
    clocks=[]
    for match in re.finditer(r'([零〇一二三四五六七八九十两\d]{1,3})\s*(?:点|[:：])(?:\s*(\d{1,2})(?:分)?)?',text):
        hour=number(match[1]); minute=int(match[2]) if match[2] else None
        prefix=text[max(0,match.start()-4):match.start()]
        if re.search(r'下午|晚上',prefix) and hour<12: hour+=12
        if '凌晨' in prefix and hour==12: hour=0
        clocks.append((hour,minute))
    result=[]
    for charge in charges:
        moment=datetime.fromisoformat(charge['charged_at'])
        if any(moment.hour==hour and (minute is None or moment.minute==minute) for hour,minute in clocks):
            result.append(charge['charge_id'])
    return result


def validate_draft(raw,session,charges):
    texts=[message['content'] for message in session['messages'] if message.get('role')=='user']
    for field in ('target_quote','issue_quote','outcome_quote'):
        value=raw.get(field,'')
        if not isinstance(value,str) or (value and not any(value in text for text in texts)):
            raise ValueError('draft_quote_not_from_user')
    quote=raw.get('target_quote','')
    basis=raw.get('target_basis','unspecified')
    owned={row['charge_id']:row for row in charges}
    if basis=='explicit_id': candidates=positive_ids(quote)
    elif basis=='clock_time': candidates=clock_targets(quote,charges)
    elif basis=='relative_order': candidates=refund_question_targets(quote,{'actor_id':session['actor_id'],'charges':charges},session['actor_id'])
    else: candidates=[]
    candidates=[identifier for identifier in candidates if identifier in owned]
    # 源引文和真实记录唯一定位才采用，不用模型任意挑选某个账户内编号。
    target=candidates[0] if len(candidates)==1 else None
    missing=[]
    if not raw.get('issue_quote','').strip(): missing.append('希望人工核查的具体问题')
    if basis!='unspecified' and not target: missing.append('希望核查哪一笔扣费')
    return {'actor_id':session['actor_id'],'charge':owned.get(target),'target_quote':quote,
            'issue':raw.get('issue_quote',''),'outcome':raw.get('outcome_quote',''),
            'missing_information':missing,'status':'incomplete' if missing else 'ready'}


def charge_summary(charge):
    return f"{charge['charge_id']}，{charge['amount_fen']/100:g} 元，{readable_time(charge['charged_at'])}，"+{'paid':'已支付','refunded':'已退款'}.get(charge['status'],'以记录为准')


def render_draft(draft,kind='preview'):
    missing=draft['missing_information']
    charge=draft.get('charge')
    if kind=='ask_missing' and not missing:
        target=(charge['charge_id']+' 的金额、时间和状态' if charge else '已核实的记录')
        return '目前没有需要你再补的必填信息。'+target+'已保留，你说明的疑问也已记在草稿里；期望结果不是必填项。有新的线索可以再补充。这次没有提交工单。'
    lines=['我先整理给你看，这次不会提交或更新工单。']
    if charge:
        lines.append('- 已核实扣费：'+charge_summary(charge)+'。')
    if draft.get('issue'):
        lines.append('- 你的反馈（尚未核实）：'+draft['issue'])
        for item in draft.get('query_findings',[]): lines.append('- 查询结果与限制：'+item)
        for item in draft.get('pending_items') or ['核实上述疑问的事实与原因，并反馈核查结论和可行处理方式。']:
            lines.append('- 待人工核查：'+item)
    if draft.get('outcome'): lines.append('- 你希望的处理结果：'+draft['outcome'])
    if missing: lines.append('还需补充：'+'、'.join(missing)+'。已有金额、时间无需重新填写。')
    else: lines.append('现有信息已足够整理核查申请，不需要重复提供金额、时间，也不强制补充期望结果；之后仍需你确认才创建工单。')
    return '\n\n'.join(lines)
