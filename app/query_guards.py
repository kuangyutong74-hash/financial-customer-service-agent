"""只读查询的保守兜底和数据源边界；不生成业务办理操作。"""
import re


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
                re.search(r'支持|收费|免费|付费|占用|消耗|够用|套餐|需要.{0,5}会员|要.{0,4}会员|要.{0,3}付费', message))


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
    return bool(totals or explicit_data or (not summary_consultation(message) and re.search(r'查|看|统计|算|给我', message)))


def requests_membership_charges(message):
    return bool(re.search(r'(?:会员|续费|套餐|平台).{0,6}(?:扣费|收费|费用|账单)|扣.{0,3}会员费|(?:扣费|会员费).{0,8}(?:记录|明细|查)', message))
