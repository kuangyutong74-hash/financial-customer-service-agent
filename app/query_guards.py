"""只读查询的保守兜底和数据源边界；不生成业务办理操作。"""
import re


def refund_progress_question(message):
    return bool(re.search(r'退款|退钱', message) and re.search(r'查|进度|到账|状态|处理到|退到', message)
                and not re.search(r'申请.{0,8}退款|退款申请.{0,5}(?:提交|办理)|帮我退款|我要退款|我想退款', message))


def complaint_question(message):
    return bool(re.search(r'怎么|如何|方式|渠道|流程', message) and re.search(r'投诉|人工核查|联系人工', message)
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
                re.search(r'支持|收费|免费|付费|基础版|占用|消耗|够用|套餐|会不会占|是否占|需要.{0,5}会员|要.{0,4}会员|要.{0,3}付费', message))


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
    totals = re.search(r'合计|总额|总收入|总支出|收入.{0,8}多少|支出.{0,8}多少', message)
    explicit_data = re.search(r'(?:查|统计|计算|算出|显示).{0,10}(?:本月|这个月|上月|月度|收支汇总)', message)
    return bool(totals or (explicit_data and not summary_consultation(message)) or (not summary_consultation(message) and re.search(r'查|看|统计|算|给我', message)))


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
