"""Streamlit 网页入口：python -m streamlit run app/web.py。"""

import sqlite3
import sys
from datetime import datetime
from pathlib import Path

# streamlit run 按文件执行时也能找到项目根目录下的 app 包。
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import streamlit as st

from app import web_support
from app.llm import ModelError
from app.session import cancel_pending, check_confirmation, create_session
from app.membership import load_plans


STATUS = {
    "submitted": "已提交，尚未到账", "processing": "处理中", "succeeded": "退款成功",
    "rejected": "申请已拒绝", "open": "等待处理", "closed": "已关闭",
}
CSS = """<style>
html, body, [data-testid="stApp"] {font-family: 'Segoe UI','Microsoft YaHei',sans-serif;}
[data-testid="stMainBlockContainer"] {max-width:1180px; padding-top:2.5rem;}
[data-testid="stMarkdownContainer"] p {line-height:1.75;}
h1 {font-weight:650 !important;}
[data-testid="stChatMessage"] {border-radius:8px; padding:1rem;}
[data-testid="stButton"] button {min-height:42px; border-radius:6px;}
[data-testid="stButton"] button:active {transform:scale(.97);}
[data-testid="stButton"] button:focus-visible {outline:3px solid #15705c;outline-offset:3px;}
[data-testid="stChatInput"] {border-radius:8px;}
.service-label {color:#39665b; font-size:14px; font-weight:600; margin-bottom:.4rem;}
@media(max-width:700px) {[data-testid="stMainBlockContainer"] {padding-top:1.2rem;}}
@media(prefers-reduced-motion:reduce) {[data-testid="stButton"] button:active {transform:none;}}
</style>"""


def confirmation_card_text(pending):
    if pending["tool"] == "create_ticket":
        category = {
            "billing": "会员扣费核查", "refund": "退款核查", "technical": "技术核查",
            "other": "人工核查",
        }.get(pending["arguments"]["category"], "人工核查")
        topic = pending["arguments"]["summary"].strip().rstrip("。！？")
        return f"{category}：{topic}。确认后创建工单，等待人工处理。"
    return pending["summary"]


def add_result(result):
    content = result["reply"]
    if result.get("ui_action"):
        pending = result["state"]["pending_operation"]
        if pending:
            confirmation = "请确认办理内容：" + pending["summary"]
            content = content.replace(confirmation, "", 1).strip()
            content = "\n\n".join(filter(None, [content, "请核对下方卡片，再决定是否办理。"]))
    st.session_state["turns"].append({
        "role": "assistant", "content": content,
        "policy_refs": result["policy_refs"],
    })


def new_session(actor_id, db_path):
    old = st.session_state.get("service_session")
    if old:
        cancel_pending(old, db_path)
    st.session_state["service_session"] = create_session(actor_id)
    st.session_state["turns"] = []


def main():
    st.set_page_config(page_title="账本通会员服务台 · 教学模拟", page_icon="💬", layout="wide")
    st.markdown(CSS, unsafe_allow_html=True)
    st.markdown('<div class="service-label">账本通 · 个人账单管理平台 / 教学模拟</div>', unsafe_allow_html=True)
    st.title("把问题说清，把事情办妥")
    st.caption("咨询套餐与报告额度，查询会员扣费，处理退款申请与人工核查。所有账户和操作均为教学模拟，请勿输入真实敏感信息。")

    try:
        db_path = web_support.ensure_web_database()
        agent = web_support.create_web_agent(db_path)
    except ModelError as error:
        st.error(str(error))
        st.info("在项目根目录配置 .env 后，刷新本页即可。")
        st.stop()
    except (sqlite3.DatabaseError, OSError, ValueError):
        st.error("无法打开网页演示数据库，请检查本地文件权限和模拟数据。")
        st.stop()

    controls, reset = st.columns([3, 1])
    with controls:
        users = {item["user_id"]: item["display_name"] for item in web_support.demo_users(db_path)}
        actor_id = st.selectbox(
            "当前模拟用户", list(users), key="actor_selector",
            format_func=lambda value: users[value] + " · " + value,
        )
    with reset:
        st.write("")
        reset_clicked = st.button("新建对话", use_container_width=True)
    session = st.session_state.get("service_session")
    if session is None or session["actor_id"] != actor_id or reset_clicked:
        new_session(actor_id, db_path)
    session = st.session_state["service_session"]
    st.caption("切换用户或新建对话会清除当前聊天并废弃待确认操作，已办理的业务记录仍保留。")
    with st.expander("套餐权益与服务范围"):
        st.table([{
            "套餐": plan["name"], "月费": f"¥{plan['fee_fen'] / 100:.2f}",
            "详细报告 / 周期": plan["report_quota"], "权益": "、".join(plan["features"]),
        } for plan in load_plans()])
        st.caption("这里只提供会员客服与模拟办理，不直接生成报告、记账或变更套餐。基础版月度汇总不占详细报告额度。")
    st.divider()

    conversation, account = st.columns([1.8, 1], gap="large")
    with conversation:
        st.subheader("与客服对话")
        if not st.session_state["turns"]:
            with st.chat_message("assistant"):
                st.write("您好，可以咨询会员规则、查询扣费记录，或申请业务办理。")
                st.caption("可以试试：我好像被扣了两次会员费，帮我查一下。")
        for turn in st.session_state["turns"]:
            with st.chat_message(turn["role"]):
                # 模型内容使用 Markdown，不作为 HTML 执行。
                policy_refs = turn.get("policy_refs", [])
                content = turn["content"]
                if turn["role"] == "assistant":
                    content = content.partition("\n\n处理说明与交接摘要（")[0]
                for policy_id in policy_refs:
                    content = content.replace(f"[{policy_id}]", "")
                content = "\n".join(line for line in content.split("\n") if line.strip() != "依据：")
                st.markdown(content)
                if policy_refs:
                    st.caption("本轮检索依据：" + "、".join(policy_refs))

        summary = session.get('resolution_summary')
        if summary:
            with st.expander('处理与交接摘要'):
                st.write('无法继续的原因：' + summary['reason'])
                st.write('已知信息：')
                for item in summary['known_facts']:
                    st.write('• ' + item)
                st.write('待办事项：')
                for item in summary['pending_items']:
                    st.write('• ' + item)
                st.info(summary['next_step'])
                st.caption('摘要不代表已建工单或人工已接单；申请平台工单仍须确认。')
        pending = session["pending_operation"]
        if pending:
            validation = check_confirmation(session, pending["confirmation_id"], db_path)
            if not validation["ok"]:
                session["pending_operation"] = None
                st.warning("待确认操作已过期或失效，请重新提出办理请求。")
                pending = None
        if pending:
            with st.container(border=True):
                st.markdown("#### 请核对办理内容")
                st.write(confirmation_card_text(pending))
                expires = datetime.fromisoformat(pending["expires_at"])
                st.caption("确认有效至 " + expires.strftime("%H:%M:%S") + "。发送新消息会使这次确认失效。")
                confirm_column, cancel_column = st.columns(2)
                if confirm_column.button("确认办理", type="primary", use_container_width=True, key="confirm_operation"):
                    with st.spinner("正在核验并办理，请稍候…"):
                        result = agent.confirm(session, pending["confirmation_id"])
                    add_result(result)
                    st.rerun()
                if cancel_column.button("取消", use_container_width=True, key="cancel_operation"):
                    add_result(agent.cancel(session, pending['confirmation_id']))
                    st.rerun()

        message = st.chat_input("请描述您的问题，按 Enter 发送", max_chars=3000, key="customer_message")
        if message:
            st.session_state["turns"].append({"role": "user", "content": message})
            with st.spinner("客服正在查询和整理信息，请稍候…"):
                try:
                    result = agent.respond(session, message)
                    add_result(result)
                except (sqlite3.DatabaseError, OSError):
                    st.session_state["turns"].append({"role": "assistant", "content": "本地服务暂不可用，尚未确认办理成功。请刷新状态后重试。"})
            st.rerun()

    with account:
        st.subheader("当前账户")
        snapshot = web_support.account_snapshot(db_path, actor_id)
        membership = snapshot["membership"]
        if membership:
            st.metric("自动续费", "已开启" if membership["auto_renew"] else "已关闭")
            st.write(f"会员费：¥{membership['fee_fen'] / 100:.2f} / 月")
            rights = snapshot["entitlements"]
            st.write("当前权益：" + rights["effective_plan_name"])
            if rights["period_active"]:
                st.caption("当前周期结束：" + rights["period_end"])
            else:
                st.caption("原付费周期尚未生效或已结束，当前按基础版解释权益。")
            if rights["report_quota"]:
                st.write(f"详细报告：已用 {rights['reports_used']} / {rights['report_quota']} 次，剩余 {rights['reports_remaining']} 次")
            else:
                st.caption("基础版不含详细报告额度，可查看月度收支汇总。")
            st.caption("关闭续费不退还既有扣费，当期权益继续有效。")
        else:
            st.info("当前没有会员记录。")
        st.divider()
        st.markdown("#### 退款申请")
        if not snapshot["refunds"]:
            st.caption("暂无退款申请，提交后会在这里显示。")
        for refund in snapshot["refunds"]:
            st.write(STATUS.get(refund["status"], refund["status"]))
            st.caption("扣费编号：" + refund["charge_id"])
            st.code(refund["refund_id"], language=None, wrap_lines=True)
        st.markdown("#### 人工工单")
        if not snapshot["tickets"]:
            st.caption("暂无人工工单。创建工单不代表问题已经解决。")
        for ticket in snapshot["tickets"]:
            st.write(ticket["summary"])
            st.caption("状态：" + STATUS.get(ticket["status"], ticket["status"]))
            st.code(ticket["ticket_id"], language=None, wrap_lines=True)
        if st.button("刷新账户状态", use_container_width=True):
            st.rerun()


if __name__ == "__main__":
    main()
