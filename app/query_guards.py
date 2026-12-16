"""只读查询的保守兜底和数据源边界；不生成业务办理操作。"""
import re
from datetime import datetime


def refund_condition_question(message, has_charge_context=False):
    """只识别只读资格询问，否定查询、引述和假设不主动补执行。"""
    direct = bool(re.search(r'退款|退费|退钱|能退|可退|可以退|申请退|哪.{0,5}退', message)
                  and re.search(r'条件|资格|符合|能退|可退|可以退|能不能退|哪.{0,8}退', message))
    contextual = (has_charge_context and re.search(r'前面那笔|前一笔|第一笔|后面那笔|后一笔|第二笔', message)
                  and re.search(r'为什么不行|为啥不行|为什么不能|退不了|不符合|不给退', message))
    return bool((direct or contextual)
                and not re.search(r'(?:不要|别|不用|无需).{0,6}(?:查|比较|核验)|如果|假如|[“”「」"]', message))


def refund_question_targets(message, context, actor_id):
    """仅将明确指代绑定到同账户上次真实查询；调用方仍须重新只读核验。"""
    explicit = list(dict.fromkeys(re.findall(r'(?<![A-Za-z0-9_-])C\d+(?![A-Za-z0-9_-])', message)))
    if explicit:
        return explicit if len(explicit) <= 4 else []
    if not context or context.get('actor_id') != actor_id:
        return []
    rows = context.get('charges', [])
    if not rows or len(rows) > 4:
        return []
    try:
        rows = sorted(rows, key=lambda r: (datetime.fromisoformat(r['charged_at']), r['charge_id']))
    except (KeyError, TypeError, ValueError):
        return []
    if re.search(r'这两笔|那两笔', message):
        return [r['charge_id'] for r in rows] if len(rows) == 2 else []
    if re.search(r'哪(?:一)?笔', message):
        return [r['charge_id'] for r in rows]
    if re.search(r'后一笔|后面(?:扣的|扣款的|支付的)?那笔|第二笔', message):
        return [rows[1]['charge_id']] if len(rows) == 2 else []
    if re.search(r'前一笔|前面(?:扣的|扣款的|支付的)?那笔|第一笔', message):
        return [rows[0]['charge_id']] if len(rows) == 2 else []
    if re.search(r'这几笔|这些扣费|刚才查到的', message):
        return [r['charge_id'] for r in rows]
    if re.search(r'这笔|那笔|刚才那笔', message) and len(rows) == 1:
        return [rows[0]['charge_id']]
    return []


def refund_progress_question(message):
    return bool(re.search(r'退款|退钱', message) and re.search(r'查|进度|到账|状态|处理到|退到', message)
                and not re.search(r'申请.{0,8}退款|退款申请.{0,5}(?:提交|办理)|帮我退款|我要退款|我想退款', message))


def handoff_record_question(message):
    """询问已存工单的内容或状态，不是继续编辑交接草稿。"""
    return bool('工单' in message and re.search(r'记录了什么|记录.{0,5}哪些|关联|状态|进度|创建了|建好|接单|解决',message)
                and not re.search(r'补充|整理|预览|准备|修改|更新|创建新',message))


def opening_source_question(message):
    return bool(re.search(r'开通|订阅',message) and re.search(r'手机|设备|来源|哪.{0,5}(?:开|操作)|操作方式',message))


def current_plan_question(message):
    question = re.sub(
        r'^\s*(?:退款|工单)(?:先|暂时)(?:不管|不聊|不查|不问)(?:了)?[，,。\s]+',
        '', message,
    )
    return bool(re.fullmatch(
        r'\s*(?:请问|帮我查一下)?\s*我(?:现在|目前|当前)?是(?:什么|哪种|哪档|哪个)(?:会员|套餐)[？?。！!\s]*',
        question,
    ))


def deferred_topics(message):
    return {
        topic for topic in ('退款', '工单')
        if re.search(r'(?:先|暂时|暂且)(?:不|别)(?:聊|管|查|问|说|处理).{0,4}'+topic, message)
        or re.search(topic+r'.{0,3}(?:先|暂时|暂且)(?:不|别)(?:聊|管|查|问|说|处理)', message)
    }


def charge_total_question(message):
    return bool(re.search(r'一共|总共|合计|总额|加起来', message)
                and re.search(r'扣费|扣了|总额|多少钱|金额', message))


def account_history_queries(message, known_facts):
    tasks=[]
    deferred = deferred_topics(message)
    for subject,tool,field,prefix in [('退款','list_refunds','refund_id','R'),('工单','list_tickets','ticket_id','T')]:
        if subject in deferred or subject not in message or re.search(r'(?<![A-Za-z0-9_-])'+prefix+r'(?:\d+|-[A-Za-z0-9_-]+)',message): continue
        if re.search(r'(?:不要|别|不用).{0,5}(?:查|列出|统计)|[“”「」"]',message): continue
        aggregate=bool(re.search(r'几个|多少[笔条张个]|哪些|全部|所有|列表|历史|申请过',message))
        if subject=='退款' and re.search(r'(?<![A-Za-z0-9_-])C\d+(?![A-Za-z0-9_-])',message) and not aggregate: continue
        query=bool(re.search(r'查|状态|进度|什么情况|申请的|申请过',message))
        new_request=bool(re.search(r'帮我申请|我要申请|申请一|创建|准备|先整理|(?:请|帮我).{0,4}(?:建|建立).{0,3}工单|(?:我想|我要|帮我|请).{0,8}(?:找人工|转人工|人工核查)',message))
        known=known_facts.get(field)
        if not new_request and (aggregate or (query and not (known and known.get('verified')))):
            tasks.append({'tool':tool,'record_id':''})
    return tasks


def complaint_question(message):
    return bool(re.search(r'怎么|如何|方式|渠道|流程|找谁|找哪个', message) and re.search(r'投诉|人工核查|联系人工|异议', message)
                and not re.search(r'不要|不用|无需|不必|如果|假如|[“”「」"]', message))


def unordered_refund_and_renewal(message):
    return bool(re.search(r'退款|退钱', message) and re.search(r'关闭|取消|停止', message) and '续费' in message
                and re.search(r'同时|一起|都要|先做哪个|先办哪个', message)
                and not re.search(r'不要|先不|不想|别|如果|假如|[“”「」"]|先.{0,3}(?:退款|退钱|关闭|取消)', message))


def normalize_record_query(name, arguments):
    if name not in ('get_refund', 'get_ticket') or not isinstance(arguments, dict) or len(arguments) != 1:
        return name, arguments
    identifier = next(iter(arguments.values()))
    if isinstance(identifier, str) and re.fullmatch(r'[RT](?=[A-Za-z0-9_-]*\d)-?[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*', identifier):
        if identifier.startswith('R'):
            return 'get_refund', {'refund_id': identifier}
        return 'get_ticket', {'ticket_id': identifier}
    return name, arguments


def summary_consultation(message):
    return bool(re.search(r'收支|汇总|每月|每个月|月度', message) and
                re.search(r'基础版|会不会占|是否占|支持|收费|免费|付费|占用|消耗|扣.{0,8}(?:次数|额度)|够用|套餐|续费|续订|还能.{0,5}看|还能.{0,5}用|也不行|不能看|用不了|需要.{0,5}会员|要.{0,4}会员|要.{0,3}付费', message))


def record_queries(message):
    tasks = []
    for clause in re.split(r'[，,。！？；;\n]', message):
        if re.search(r'(?:不要|别|不用|无需|不必|不想|先不).{0,6}(?:查|查询|查看|核对)', clause):
            continue
        if not re.search(r'查|进度|状态|到账|处理|结果|阶段|进展|详情|主题|存在|有这|有没有|有无|在不在|情况|怎么样|什么', clause):
            continue
        identifiers = re.findall(r'(?<![A-Za-z0-9_-])[RT](?=[A-Za-z0-9_-]*\d)-?[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*(?![A-Za-z0-9_-])', clause)
        for identifier in identifiers:
            task = {'tool': 'get_refund' if identifier.startswith('R') else 'get_ticket', 'record_id': identifier}
            if task not in tasks:
                tasks.append(task)
    return tasks


def needs_summary_data(message):
    """仅识别明确索要个人收支数据的表达；权益咨询继续走套餐资料。"""
    summary = re.search(r'(?:月度|每月|本月|这个月|上月|每个月).{0,8}(?:收支|收入|支出|汇总)|收支汇总', message)
    if not summary:
        return False
    return bool(explicit_summary_data(message) or (not summary_consultation(message) and re.search(r'查|看|统计|算|给我', message)))


def explicit_summary_data(message):
    return bool(re.search(r'合计|总额|总收入|总支出|收入.{0,8}多少|支出.{0,8}多少', message)
                or re.search(r'(?:查|统计|计算|算出|显示).{0,10}(?:本月|这个月|上月|月度|收支汇总)', message))


def summary_limitation_followup(message, messages):
    """只解释已有数据限制的矛盾追问，不截获新的查询或办理请求。"""
    if (not re.search(r'为什么|为何|怎么|矛盾|不是说|却说', message)
            or not re.search(r'刚才|之前|前面|先前|不是说', message)
            or not re.search(r'汇总|收支|算不了|不能算', message)
            or re.search(r'帮我|替我|给我|查一下|查查|退款|工单|人工|续费|升级|导出', message)):
        return False
    # 连续追问时，上一条可能是旧版本的简短权益回复；沿同一话题回查限制依据。
    for turn in reversed(messages[:-1][-8:]):
        content=turn.get('content','')
        if turn.get('role')=='user' and not re.search(r'汇总|收支|收入|支出|不能算|算不了',content):
            break
        if (turn.get('role')=='assistant' and '汇总' in content
                and re.search(r'没有个人记账流水|缺少.{0,6}(?:流水|收支数据)', content)):
            return True
    return False


def requests_membership_charges(message):
    return bool(re.search(r'(?:会员|续费|套餐|平台).{0,6}(?:扣费|收费|费用|账单)|扣.{0,3}会员费|(?:扣费|会员费).{0,8}(?:记录|明细|查)', message))


def charge_detail_targets(message):
    targets = re.findall(r'(?<![A-Za-z0-9_-])C\d+(?![A-Za-z0-9_-])', message)
    if re.search(r'核对|查|多少|金额|已.{0,3}退|退了|退款状态', message):
        return list(dict.fromkeys(targets))
    return []


def explicit_account_queries(message):
    """只补齐当前文本明确的只读请求，不推断办理、假设或历史诉求。"""
    tasks = []
    for clause in re.split(r'[，,。！？；;\n]', message):
        if re.search(r'不要|别|不用|无需|不必|先不|如果|假如|例如|比如|[“”「」"]', clause):
            continue
        if not re.search(r'查|看看|看一下', clause):
            continue
        names = []
        if requests_membership_charges(clause) and not needs_summary_data(clause):
            names.append('list_charges')
        if re.search(r'自动续费.{0,6}(?:状态|开关|开着|开启|关闭)', clause):
            names.append('get_membership')
        if re.search(r'(?:详细报告|报告).{0,6}(?:额度|剩余|次数)', clause):
            names.append('get_entitlements')
        for name in names:
            task = {'tool': name, 'record_id': ''}
            if task not in tasks:
                tasks.append(task)
    return tasks


def membership_information_queries(message, known_membership=False):
    """按请求的信息字段选择权益接口，不要求用户必须说‘查询’。"""
    for clause in re.split(r'[，,。！？；;\n]', message):
        if re.search(r'(?:不要|别|不用|无需).{0,5}(?:查|查询)|[“”「」"]', clause):
            continue
        subject = known_membership or re.search(r'会员|权益|套餐|报告', clause)
        if subject and re.search(r'到期|有效期|用到|还能用|能用多久|什么时候结束|何时结束', clause):
            return [{'tool':'get_entitlements', 'record_id':''}]
    return []


def query_coverage(plan, calls):
    """只证明规划查询是否执行，不宣称覆盖了用户的全部自然语言诉求。"""
    rows = []
    for task in plan:
        matches = [c for c in calls if c.get('request', {}).get('tool') == task['tool'] and
                   (not task['record_id'] or task['record_id'] in c['request'].get('arguments', {}).values())]
        code = matches[-1]['result'].get('code') if matches else None
        status = ('answered' if code == 'OK' else 'not_found' if code == 'NOT_FOUND' else
                  'failed' if matches else 'needs_information' if task['tool'] in ('get_ticket', 'get_refund') else 'unexecuted')
        rows.append({**task, 'status': status, 'result_code': code})
    return rows


def renewal_rule_question(message):
    """识别询问取消续费影响；不把单纯办理或查开关当成规则解释。"""
    return bool(re.search(r'取消|关闭|停止|停掉', message) and '续费' in message and
                re.search(r'影响|权益|退还|退钱|退费|退.*钱|会不会|是不是|还能|能不能', message))


def refund_eligibility_question(message):
    targets = list(dict.fromkeys(re.findall(r'(?<![A-Za-z0-9_-])C\d+(?![A-Za-z0-9_-])', message)))
    if len(targets) != 1 or re.search(r'不要.{0,8}查|别.{0,8}查|不用.{0,8}查|如果|假如|[“”「」"]', message):
        return None
    if re.search(r'(?:是否|能否|可不可以|能不能|可以|可否).{0,8}(?:退款|退费|退)|(?:符合|满足).{0,8}退款.{0,4}条件', message):
        return targets[0]
    return None
