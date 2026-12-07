"""少量业务规则的关键词检索：返回原文和来源，不生成办理结果。"""

import json
import re
from pathlib import Path

from app.db import PROJECT_ROOT


POLICY_PATH = PROJECT_ROOT / "evaluation" / "policies.json"

# 同义表达只用于查找资料，不存储答案或操作结果。
CONCEPTS = (
    ("自动续费", "续费", "续订", "自动扣款", "自动续订"),
    ("权益", "会员还能用", "会员还能使用", "会员到期"),
    ("会员费", "费用", "多少钱", "收费", "价格"),
    ("重复扣费", "扣了两次", "扣两次", "扣了两笔", "重复收费"),
    ("退款", "退钱", "退费", "退回扣款"),
    ("到账", "打款", "退到卡", "退回账户"),
    ("工单", "人工", "核查", "投诉", "转接客服"),
    ("套餐", "基础版", "标准会员", "高级会员", "免费版", "升级", "降级"),
    ("额度", "次数", "报告", "用完", "分析报告"),
)


def load_policies(policy_path=None):
    """读取且校验资料，资料缺失时由工具层明确返回失败。"""
    path = Path(policy_path) if policy_path is not None else POLICY_PATH
    with path.open(encoding="utf-8-sig") as file:
        policies = json.load(file)
    if not isinstance(policies, list):
        raise ValueError("业务资料必须为数组")
    identifiers = set()
    for item in policies:
        if not isinstance(item, dict) or any(
            not isinstance(item.get(key), str) or not item[key].strip()
            for key in ("policy_id", "title", "content")
        ):
            raise ValueError("规则必须具有非空 policy_id、title 和 content")
        if item["policy_id"] in identifiers:
            raise ValueError("规则编号重复")
        identifiers.add(item["policy_id"])
    # 套餐原文来自同一份机器可读目录，避免价格、权益和报告额度出现多份不同定义。
    from app.membership import PLAN_PATH, load_plans
    if path.resolve() == POLICY_PATH.resolve():
        for plan in load_plans():
            policies.append({
                "policy_id": plan["policy_id"], "title": "账本通" + plan["name"] + "套餐",
                "content": f"{plan['name']}每月{plan['fee_fen']}分，详细分析报告每会员周期{plan['report_quota']}次。"
                           + "权益：" + "、".join(plan["features"]) + "。基础版月度收支汇总不占详细报告额度。",
            })
    return policies


def retrieve_policies(query, policies, limit=3):
    """同义词匹配优先，汉字二元词重合补充；无依据则返回空列表。"""
    normalized = query.casefold()
    matched_concepts = [
        group for group in CONCEPTS if any(term in normalized for term in group)
    ]
    # 排除常见问句用语，减少无关规则因“可以”等表达而被检出。
    stopwords = {"可以", "是否", "怎么", "如何", "什么", "请问", "帮我", "一下"}

    def bigrams(text):
        return {
            part[index:index + 2]
            for part in re.findall(r"[\u4e00-\u9fff]+", text)
            for index in range(len(part) - 1)
        } - stopwords

    query_terms = bigrams(normalized)
    ranked = []
    for item in policies:
        text = (item["title"] + " " + item["content"]).casefold()
        concept_count = sum(any(term in text for term in group) for group in matched_concepts)
        overlap = len(query_terms & bigrams(text))
        exact_id = item["policy_id"].casefold() in normalized
        if exact_id or concept_count or overlap >= 2:
            score = 100 * exact_id + 10 * concept_count + overlap
            ranked.append((score, item))
    ranked.sort(key=lambda entry: (-entry[0], entry[1]["policy_id"]))
    return [
        {key: item[key] for key in ("policy_id", "title", "content")}
        for _, item in ranked[:limit]
    ]
