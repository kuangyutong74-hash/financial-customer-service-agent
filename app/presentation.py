"""聊天展示清理和表达阶段的保守检查；不更改业务工具或授权。"""
import json
import re
from decimal import Decimal
from datetime import datetime, timedelta, timezone


def customer_text(text):
    text = re.sub(r'\[(?:MEM|REF|TKT|PLAN)-[A-Z0-9_-]+\]', '', text)
    text = re.sub(r'(?<![A-Za-z0-9_-])(?:MEM|REF|TKT|PLAN)-[A-Z0-9_-]+(?![A-Za-z0-9_-])', '', text)
    text = re.sub(r'(?m)^\s*(?:依据|本轮检索依据)[：:].*$', '', text)
    return text.strip()


DATE_PATTERN = re.compile(r'(?:\d{4}\s*年\s*)?\d{1,2}\s*月\s*\d{1,2}\s*日(?:\s*\d{1,2}(?:[:：]\d{2}|点(?:\d{1,2}分)?))?|\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:\d{2})?)?')
UUID_PATTERN = r'[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}'
TIME_PATTERN = re.compile(r'(?<![\d:+-])(?:[01]?\d|2[0-3]):[0-5]\d(?::[0-5]\d)?(?![\d:])')
HOUR_PATTERN = re.compile(r'(?<!\d)(凌晨|早上|上午|中午|下午|傍晚|晚上)?\s*(\d{1,2})\s*点(?:\s*(半|一刻|三刻|整|\d{1,2}分))?')


def reply_observations(calls):
    """保留记录之间的真实关系，不把同轮查询误当成已写入工单。"""
    records=[]
    for call in calls:
        result=call.get('result',{})
        if result.get('ok') or result.get('code')=='ALREADY_EXISTS':
            data=result.get('data')
            if data:
                records.append({'source':call.get('request',{}).get('tool'),'values':data})
    return records


def _date_evidence(calls):
    dates, moments = set(), set()
    def visit(value):
        if isinstance(value,dict):
            for key,item in value.items():
                if key in ('period_start','period_end','charged_at','created_at','updated_at','checked_at') and isinstance(item,str):
                    try:
                        parsed=datetime.fromisoformat(item.replace('Z','+00:00'))
                        dates.add(parsed.date())
                        moments.add(parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone(timedelta(hours=8))))
                        if key=='period_end' and parsed.time().isoformat()=='00:00:00':
                            dates.add((parsed-timedelta(days=1)).date())
                    except ValueError:
                        pass
                else:
                    visit(item)
        elif isinstance(value,list):
            for item in value: visit(item)
    for record in reply_observations(calls): visit(record['values'])
    return dates,moments


def _valid_dates(candidate,calls):
    dates,moments=_date_evidence(calls)
    for match in DATE_PATTERN.finditer(candidate):
        value=match[0]
        try:
            if '月' in value:
                parts=[int(x) for x in re.findall(r'\d+',value)]
                if '年' not in value:
                    years={date.year for date in dates if date.month==parts[0] and date.day==parts[1]}
                    if len(years)!=1: return False
                    parts=[years.pop(),*parts]
                parsed=datetime(*parts[:3],*(parts[3:5] if len(parts)>3 else []),tzinfo=timezone(timedelta(hours=8)))
                timed=len(parts)>3
            else:
                parsed=datetime.fromisoformat(value.replace('Z','+00:00'))
                timed='T' in value
                if not parsed.tzinfo: parsed=parsed.replace(tzinfo=timezone(timedelta(hours=8)))
            if (timed and parsed not in moments) or (not timed and parsed.date() not in dates):
                return False
        except ValueError:
            return False
    return True


def unverified_nonarrival_claim(text):
    """状态只支持尚未确认到账；用户反馈及明确否定这种推断可以保留。"""
    pattern=r'(?:尚未|还未|仍未|未|还没|没有|没)(?:有)?(?:退款)?(?:到账|到(?:你|您)?(?:的)?(?:账户|账上|银行卡|卡里)|回到(?:你|您)?(?:的)?(?:账户|银行卡)|回来)'
    for match in re.finditer(pattern,text):
        prefix=re.split(r'[，,。！？；;\n]',text[:match.start()])[-1]
        if re.search(r'(?:不能|无法|不应|不可)(?:据此)?(?:确认|确定|断言|认定|判断|说)(?:退款|这笔退款|钱|款项|是否|是不是|仍然|还|就|为|是|已|真的|[“”「」\"\x27])*$',prefix):
            continue
        if re.search(r'(?:用户|你|您)(?:反馈|反映|说|提到|描述)[：:、“\"]?$',prefix):
            continue
        return True
    return False


def assess_reply(candidate, factual_draft, calls, question=''):
    """返回可审计拒绝原因；日期、编号、金额和状态分别校验。"""
    def reject(code):
        return {'accepted':False,'text':None,'reasons':[code]}
    if not isinstance(candidate, str) or not candidate.strip() or len(candidate) > 2500:
        return reject('invalid_text')
    candidate = customer_text(candidate)
    if re.search(r'(?:未找到|没(?:有)?查到|查无|不存在).{0,15}退款|退款.{0,8}(?:未找到|不存在|查无)',candidate):
        absence_evidence=any(
            (c.get('request',{}).get('tool')=='get_refund' and c.get('result',{}).get('code')=='NOT_FOUND')
            or (c.get('request',{}).get('tool')=='get_refunds_for_charge' and c.get('result',{}).get('ok') and not (c['result'].get('data') or {}).get('refunds'))
            for c in calls)
        if not absence_evidence:
            return reject('unverified_refund_absence')
    for sentence in re.split(r'[。！？\n]',candidate):
        if (re.search(r'开启|打开|恢复',sentence) and '续费' in sentence
                and re.search(r'可以办理|能办理|帮你.{0,5}(?:开启|打开|恢复)|确认后.{0,5}(?:执行|开启|打开|恢复)|准备.{0,8}(?:开启|打开|恢复)',sentence)
                and not re.search(r'不能|无法|不支持|没有.{0,4}接口',sentence)):
            return reject('unsupported_activation_capability')
    if re.search(r'(?:平台|页面|入口|菜单|应用).{0,12}(?:自行|自己|点击|操作).{0,10}生成|(?:自行|自己).{0,8}生成.{0,5}报告',candidate):
        return reject('unsupported_report_channel')
    # A known period boundary does not establish a future reset event.
    for sentence in re.split(r'[。！？；;\n]', candidate):
        if (re.search(r'额度|次数', sentence)
                and re.search(r'\d{4}-\d{1,2}-\d{1,2}|\d+\s*[年月日号]|月底|到期|下[一个]*周期开始', sentence)
                and re.search(r'重置|清零|补满|刷新', sentence)
                and not re.search(r'不会|不能|不一定|不等于|不代表|无需|是否', sentence)):
            return reject('unverified_quota_reset')
        if re.search(r'家庭账本.{0,18}(?:没有次数限制|不限次数|无限次)', sentence):
            return reject('unverified_feature_limit')
        if re.search(r'最近一笔.{0,12}(?:扣费|会员记录|付款|支付)', sentence) and not any(
            call.get('request', {}).get('tool') == 'list_charges' and call.get('result', {}).get('ok')
            for call in calls
        ):
            return reject('unverified_latest_charge')
    evidence = factual_draft + json.dumps(reply_observations(calls), ensure_ascii=False)
    identifiers = r'(?<![A-Za-z0-9_-])[CRTMU](?:\d+|-[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*)(?![A-Za-z0-9_-])'
    if set(re.findall(identifiers, candidate)) - set(re.findall(identifiers, evidence)):
        return reject('unknown_record')
    if not _valid_dates(candidate,calls):
        return reject('unsupported_date')
    times={moment.strftime(format) for moment in _date_evidence(calls)[1] for format in ('%H:%M','%H:%M:%S')}
    for match in TIME_PATTERN.finditer(DATE_PATTERN.sub('',candidate)):
        value=match[0]
        if len(value.split(':')[0])==1: value='0'+value
        if value not in times:
            return reject('unsupported_time')
    moments=_date_evidence(calls)[1]
    for match in HOUR_PATTERN.finditer(DATE_PATTERN.sub('',candidate)):
        period,hour,minute=match.groups()
        hour=int(hour)
        if period in ('下午','傍晚','晚上') and hour<12: hour+=12
        if period=='凌晨' and hour==12: hour=0
        minute=({'半':30,'一刻':15,'三刻':45,'整':0}.get(minute) if minute in ('半','一刻','三刻','整') else int(minute[:-1]) if minute else None)
        if not any(moment.hour==hour and (minute is None or moment.minute==minute) for moment in moments):
            return reject('unsupported_time')
    numbers = lambda s: {Decimal(x) for x in re.findall(r'\d+(?:\.\d+)?', s)}
    numeric_evidence = factual_draft + json.dumps([c.get('result', {}).get('data') for c in calls], ensure_ascii=False)
    money = r'(\d+(?:\.\d+)?)\s*元'
    supported_money = {Decimal(value) for value in re.findall(money, factual_draft)}
    supported_money.update(Decimal(value)/100 for value in re.findall(r'"[A-Za-z_]*_fen"\s*:\s*(\d+)', numeric_evidence))
    if {Decimal(value) for value in re.findall(money, candidate)} - supported_money:
        return reject('unsupported_number')
    numeric_evidence+=' '+ ' '.join(str(Decimal(value)/100) for value in re.findall(r'"[A-Za-z_]*_fen"\s*:\s*(\d+)',numeric_evidence))
    clean_numbers=lambda text: re.sub(UUID_PATTERN,'',HOUR_PATTERN.sub('',TIME_PATTERN.sub('',DATE_PATTERN.sub('',text))))
    if numbers(clean_numbers(candidate)) - numbers(clean_numbers(numeric_evidence)):
        return reject('unsupported_number')
    if re.search(r'(?:我已|已为你|已为您|已帮你|已替你).{0,20}(?:提交|办理|关闭|创建|生成|退款)', candidate):
        return reject('unsupported_execution_claim')
    if re.search(r'确认按钮|确认卡片|点击确认', candidate) and re.search(r'已(?:准备|生成|创建)', candidate):
        return reject('invented_confirmation')
    for sentence in re.split(r'[。！？\n]',candidate):
        if (re.search(r'不能|无法|不支持',sentence) and re.search(r'关闭(?:自动)?续费|停掉(?:自动)?续费',sentence)
                and not re.search(r'未经确认|未确认|没有确认|确认前|跳过确认|绕过确认|确认后|另行确认|需要确认|你确认',sentence)):
            return reject('unsupported_capability_denial')
    for call in calls:
        name, result = call.get('request', {}).get('tool'), call.get('result', {})
        if not result.get('ok'):
            continue
        data = result.get('data') or {}
        if name in ('get_refund', 'get_ticket'):
            fields = ('refund_id', 'charge_id') if name == 'get_refund' else ('ticket_id', 'summary')
            if question and name=='get_ticket':
                fields = (('ticket_id','summary') if re.search(r'主题|核查什么|主要问题|核查事项',question) else
                          ('ticket_id',) if re.search(r'工单号|工单编号|工单.{0,6}(?:状态|进度|详情)|查.{0,6}工单',question) else ())
            if any(str(data[k]) not in candidate for k in fields if data.get(k)):
                return reject('missing_record_detail')
            if name=='get_ticket':
                stored=' '.join(str(data.get(k,'')) for k in ('summary','known_facts','pending_items'))
                for sentence in re.split(r'[。！？\n]',candidate):
                    if '工单' in sentence:
                        for clause in re.split(r'[，,；;]',sentence):
                            if re.search(r'记录|关联|包含|记下',clause) and not re.search(r'没有|未|不包含',clause):
                                if re.search(r'关联情况|关联信息|退款编号|扣费编号',clause) and not re.search(r'(?<![A-Za-z0-9])[RC]\d+',stored):
                                    return reject('unverified_ticket_content')
                                if set(re.findall(identifiers,clause)) - set(re.findall(identifiers,stored)) - {data.get('ticket_id')}:
                                    return reject('unverified_ticket_content')
                if data.get('status')=='open' and re.search(r'人工(?:还|尚|仍)?(?:没有|没|未)(?:接手|接单)',candidate):
                    return reject('unverified_human_acceptance')
            if name=='get_refund' and data.get('status') in ('submitted','processing') and unverified_nonarrival_claim(candidate):
                return reject('unverified_refund_arrival')
            if data.get('status') in ('submitted', 'processing', 'open'):
                for match in re.finditer(r'已(?:经)?到账|退款成功|问题已解决|人工已接单', candidate):
                    if not re.search(r'不代表|尚未|未确认|不能确认|不等于', candidate[max(0,match.start()-8):match.start()]):
                        return reject('false_record_status')
        if name == 'get_membership':
            contradiction = r'自动续费(?:已经|目前|现在|已)?开启' if not data['auto_renew'] else r'自动续费(?:已经|目前|现在|已)?关闭'
            if re.search(contradiction, candidate):
                return reject('membership_status_conflict')
    return {'accepted':True,'text':candidate,'reasons':[]}


def checked_reply(candidate, factual_draft, calls):
    return assess_reply(candidate,factual_draft,calls)['text']
