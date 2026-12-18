"""Streamlit 网页入口：python -m streamlit run app/web.py。"""

import sqlite3
import re
import sys
from datetime import datetime
from pathlib import Path

# streamlit run 按文件执行时也能找到项目根目录下的 app 包。
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import streamlit as st

from app import web_support
from app import chat_history
from app.presentation import customer_text
from app.llm import ModelError
from app.session import cancel_pending, check_confirmation, create_session
from app.membership import load_plans


REFUND_STATUS = {
    "submitted": "已提交，尚未确认到账", "processing": "退款处理中，尚未确认到账",
    "succeeded": "退款成功", "rejected": "申请已拒绝",
}
TICKET_STATUS = {"open": "等待处理，尚未确认接单", "processing": "工单处理中，尚未确认问题已解决", "closed": "工单已关闭"}
CSS = """<style>
:root {--service-green:#14654f; --service-ink:#192c25; --service-muted:#53675e; --service-line:#dce5df; --service-canvas:#f5f7f6;}
html, body, [data-testid="stApp"] {font-family:'Segoe UI','Microsoft YaHei',sans-serif; color:var(--service-ink);}
h1, h2, h3, p, label, input, textarea, button {font-family:'Segoe UI','Microsoft YaHei UI','Microsoft YaHei',sans-serif !important;}
[data-testid="stAppViewContainer"] {background:var(--service-canvas);}
[data-testid="stHeader"] {height:2.5rem; min-height:2.5rem;}
[data-testid="stToolbar"] {height:2.5rem; min-height:2.5rem; align-items:center;}
[data-testid="stMainBlockContainer"] {max-width:1680px; padding:3rem 1.5rem 3rem;}
[data-testid="stSidebar"] {background:#fff; border-right:1px solid var(--service-line);}
[data-testid="stSidebar"] > div:first-child {padding-top:0.75rem;}
[data-testid="stSidebar"] h2 {font-size:1.5rem; padding-top:0;}
h1 {font-size:1.9rem !important; font-weight:650 !important; letter-spacing:-.025em; padding-top:0 !important; text-wrap:balance;}
h3 {font-size:1.12rem !important; font-weight:650 !important; padding-top:0 !important;}
[data-testid="stMarkdownContainer"] p {line-height:1.75; overflow-wrap:anywhere;}
[data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p {color:var(--service-muted);}
.st-key-conversation_panel, .st-key-account_panel, .st-key-service_records {background:#fff; border:1px solid var(--service-line); border-radius:14px; padding:1.25rem;}
.conversation-intro {margin:-0.5rem 0 0; font-size:0.8rem; line-height:1.4; color:var(--service-muted);}
.st-key-chat_history {min-width:0; overscroll-behavior-y:contain; scrollbar-width:thin; scrollbar-color:#a9bfb3 transparent;}
@media(min-width:901px) {
    [data-testid="stColumn"]:has(.st-key-account_sidebar) {
        position:sticky; top:4rem; align-self:flex-start;
        max-height:calc(100dvh - 5rem); overflow-y:auto; overscroll-behavior-y:contain;
    }
}
[data-testid="stChatMessage"] {background:#f4f7f5; border-radius:12px; padding:1rem;}
[class*="st-key-user_turn_"] [data-testid="stChatMessage"] {
    background:#eaf3ee; width:fit-content; max-width:88%; margin-inline-start:auto; flex-direction:row-reverse;
}
[data-testid="stChatMessageContent"] {min-width:0; flex:1; overflow-wrap:anywhere;}
[data-testid="stMetricValue"] {font-size:1.55rem; font-variant-numeric:tabular-nums;}
[data-testid="stButton"] button {min-height:44px; border-radius:8px; border-color:var(--service-line); transition:background-color .16s ease-out;}
[data-testid="stButton"] button:hover {border-color:var(--service-green);}
[data-testid="stButton"] button:focus-visible, [data-testid="stChatInput"]:focus-within {outline:2px solid var(--service-green); outline-offset:3px;}
[data-testid="stChatInput"] {border-radius:10px;}
[data-testid="stCode"] {font-size:.8rem;}
[data-testid="stExpander"] {background:#fff; border-color:var(--service-line); border-radius:10px;}
.service-brand {display:flex; align-items:center; gap:10px; margin-bottom:24px; font-size:22px; font-weight:700;}
.service-brand svg {width:34px; height:34px; flex-shrink:0;}
.welcome {padding:40px 12px 20px; text-align:center;}
.welcome svg {width:48px; height:48px; color:var(--service-green); margin-bottom:16px;}
.welcome h2 {font-size:1.5rem; font-weight:600; padding:0 0 8px;}
.welcome p {color:var(--service-muted); font-size:14px; margin:0;}
.service-footnote {font-size:12px; color:var(--service-muted); text-align:center; padding-top:8px;}
::selection {background:#cde6d8; color:#163e2d;}
textarea {caret-color:var(--service-green);}
a {text-underline-offset:3px;}
@media(max-width:900px) {[data-testid="stMainBlockContainer"] {padding:3rem 1rem 2rem;} [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] .st-key-account_sidebar) {flex-direction:column;} [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] .st-key-account_sidebar) > [data-testid="stColumn"] {width:100% !important; flex:1 1 100% !important;} h1 {font-size:1.5rem !important;}}
@media(max-width:600px) {.welcome {padding:24px 0 16px;} .welcome h2 {font-size:1.25rem;} .st-key-chat_history [data-testid="stHorizontalBlock"], .st-key-account_panel [data-testid="stHorizontalBlock"] {flex-wrap:nowrap;} .st-key-chat_history [data-testid="stColumn"], .st-key-account_panel [data-testid="stColumn"] {min-width:0; width:auto !important; flex:1 1 0 !important;} .st-key-chat_history button p {font-size:14px;}}
@media(prefers-reduced-motion:reduce) {[data-testid="stButton"] button {transition:none;}}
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
        persist_current(db_path)
    st.session_state["service_session"] = create_session(actor_id)
    st.session_state["turns"] = []
    st.query_params['chat'] = st.session_state['service_session']['session_id']


def persist_current(db_path):
    try:
        chat_history.save(db_path, st.session_state['history_workspace'],
                          st.session_state['service_session'], st.session_state['turns'])
        return True
    except (sqlite3.DatabaseError, OSError):
        st.warning('对话暂未保存到本地，请先导出记录，稍后再试；当前聊天仍保留在页面中。')
        return False


def main():
    st.set_page_config(page_title="账本通会员服务台 · 教学模拟", page_icon="💬", layout="wide")
    st.markdown(CSS, unsafe_allow_html=True)
    st.title("把问题说清，把事情办妥")
    st.caption("账本通会员服务台 · 查询有依据，办理需确认。所有账户和操作均为教学模拟。")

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

    # URL中的随机空间标识让同一浏览器刷新后找回记录，不把模拟用户编号当访问凭证。
    workspace = st.query_params.get('workspace', '')
    if not re.fullmatch(r'[A-Za-z0-9_-]{43}', workspace):
        workspace = chat_history.new_workspace()
        st.query_params['workspace'] = workspace
    st.session_state['history_workspace'] = workspace
    users = {item['user_id']: item['display_name'] for item in web_support.demo_users(db_path)}
    if 'service_session' not in st.session_state:
        try:
            restored = chat_history.load(db_path, workspace, st.query_params.get('chat', ''))
        except (sqlite3.DatabaseError, OSError, ValueError, KeyError):
            restored = None
            st.warning('暂时无法读取本地历史对话，请保留当前网址，稍后重试。')
        if restored and restored['session']['actor_id'] in users:
            st.session_state['service_session'] = restored['session']
            st.session_state['turns'] = restored['turns']
            st.session_state['actor_selector'] = restored['session']['actor_id']

    with st.sidebar:
        st.markdown('''<div class="service-brand"><svg viewBox="0 0 36 36" fill="none" aria-hidden="true"><rect width="36" height="36" rx="10" fill="#14654f"/><path d="M11 10h14v17H11a3 3 0 0 1-3-3V13a3 3 0 0 1 3-3Z" stroke="white" stroke-width="1.7"/><path d="M13 15h7m-7 5h7M11 10v17" stroke="white" stroke-width="1.7" stroke-linecap="round"/></svg>账本通</div>''', unsafe_allow_html=True)
        st.button("新建对话", icon=":material/add:", use_container_width=True, key="new_conversation",
                  on_click=new_session,args=(st.session_state.get('actor_selector',next(iter(users))),db_path))
        st.divider()
        users = {item["user_id"]: item["display_name"] for item in web_support.demo_users(db_path)}
        actor_id = st.selectbox(
            "当前模拟用户", list(users), key="actor_selector",
            format_func=lambda value: users[value] + " · " + value,
        )
        st.caption("对话自动保存到本地，刷新可恢复。新建或切换对话会废弃未确认操作，历史聊天和已办理记录保留。")
        st.divider()
        st.markdown("**服务范围**")
        st.write("套餐与权益咨询\n\n会员扣费与进度查询\n\n取消续费、退款及人工核查")
        st.caption("请勿输入真实身份证、银行卡或其他敏感信息。")
    session = st.session_state.get("service_session")
    if session is None or session["actor_id"] != actor_id:
        new_session(actor_id, db_path)
    session = st.session_state["service_session"]
    st.query_params['chat'] = session['session_id']
    persist_current(db_path)
    with st.sidebar:
        try:
            histories = chat_history.list_conversations(db_path, workspace, actor_id)
        except (sqlite3.DatabaseError, OSError):
            histories = []
        if histories and any(row['conversation_id'] == session['session_id'] for row in histories):
            titles = {row['conversation_id']: row['title'] for row in histories}
            ids = list(titles)
            # 明确切换后才加载记录，当前会话始终以自己的ID选中。
            selected = st.selectbox('历史对话', ids, index=ids.index(session['session_id']),
                                    format_func=lambda value: titles[value]+' · '+value[:8], key='history_selector_'+actor_id+'_'+session['session_id'])
            if selected != session['session_id']:
                try:
                    restored = chat_history.load(db_path, workspace, selected, actor_id)
                except (sqlite3.DatabaseError, OSError, ValueError, KeyError):
                    restored = None
                    st.warning('这段历史对话暂时无法打开，请稍后重试；当前对话仍保留。')
                if restored:
                    cancel_pending(session, db_path)
                    persist_current(db_path)
                    st.session_state['service_session'] = restored['session']
                    st.session_state['turns'] = restored['turns']
                    st.session_state['history_selector_'+actor_id+'_'+selected] = selected
                    st.query_params['chat'] = selected
                    st.rerun()
        st.download_button('导出当前对话', chat_history.export_markdown(st.session_state['turns']),
                           file_name='账本通客服对话.md', mime='text/markdown', use_container_width=True,
                           on_click='ignore')
        with st.expander("套餐权益与服务范围"):
            for plan in load_plans():
                st.markdown(f"**{plan['name']} · ¥{plan['fee_fen'] / 100:g}/月**")
                st.caption(f"详细报告 {plan['report_quota']} 次/周期 · " + "、".join(plan['features']))
            st.caption("基础版月度汇总不占详细报告额度。本系统不直接生成报告、记账或变更套餐。")

    conversation, account = st.columns([3, 1], gap="medium")
    quick_message = None
    with conversation, st.container(border=False, key="conversation_panel"):
        st.subheader("与客服对话", anchor=False)
        st.markdown('<div class="conversation-intro">咨询、查询和办理都可以从这里开始。</div>', unsafe_allow_html=True)
        # 有内容时随消息自然展开，避免长回复与确认卡困在局部滚动框中。
        with st.container(height=430, border=False, key="chat_history"):
            if not st.session_state["turns"]:
                st.markdown('''<div class="welcome"><svg viewBox="0 0 48 48" fill="none" aria-hidden="true"><path d="M39 22c0 9-7 15-16 15h-6l-8 6v-12a16 16 0 0 1-3-9C6 13 13 7 23 7s16 6 16 15Z" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/><path d="M16 19h14m-14 7h9" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg><h2>今天有什么可以帮你？</h2><p>可以先问规则、查记录，再决定是否办理。</p></div>''', unsafe_allow_html=True)
                first, second = st.columns(2)
                suggestions = [
                    (first, "了解套餐权益", "我只想看月度收支汇总，需要买会员吗？", ":material/info:"),
                    (second, "查询会员扣费", "帮我查询本平台的会员扣费记录。", ":material/receipt_long:"),
                    (first, "查看报告额度", "我的套餐和详细报告剩余次数是多少？", ":material/description:"),
                    (second, "了解人工核查", "如果对会员扣费有异议，怎么申请人工核查？", ":material/support_agent:"),
                ]
                for index, (column, label, prompt, icon) in enumerate(suggestions):
                    if column.button(label, key=f"suggestion_{index}", icon=icon, use_container_width=True):
                        quick_message = prompt
            for index, turn in enumerate(st.session_state["turns"]):
                role = turn["role"]
                if role == "user":
                    with st.container(key=f"user_turn_{index}"):
                        with st.chat_message(role, avatar=":material/person:"):
                            st.markdown(turn["content"])
                else:
                    with st.chat_message(role, avatar=":material/support_agent:"):
                        st.markdown(customer_text(turn["content"]))

            summary = session.get('resolution_summary')
            if summary:
                with st.expander('处理与交接摘要', expanded=False):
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
                        persist_current(db_path)
                        st.rerun()
                    if cancel_column.button("取消", use_container_width=True, key="cancel_operation"):
                        add_result(agent.cancel(session, pending['confirmation_id']))
                        persist_current(db_path)
                        st.rerun()

            response_status = st.empty()
        message = st.chat_input("请描述您的问题，按 Enter 发送", max_chars=3000, key="customer_message_"+session['session_id'])
        message = message or quick_message
        if message:
            st.session_state["turns"].append({"role": "user", "content": message})
            with response_status.container(), st.spinner("客服正在查询和整理信息，请稍候…"):
                try:
                    result = agent.respond(session, message)
                    add_result(result)
                except (sqlite3.DatabaseError, OSError):
                    st.session_state["turns"].append({"role": "assistant", "content": "本地服务暂不可用，尚未确认办理成功。请刷新状态后重试。"})
            persist_current(db_path)
            st.rerun()

    with account:
        snapshot = web_support.account_snapshot(db_path, actor_id)
        with st.container(border=False, key="account_sidebar"):
            account_tab, progress_tab = st.tabs(["当前账户", "办理进度"])
        with account_tab, st.container(border=False, key="account_panel"):
            heading, refresh = st.columns([2, 1], vertical_alignment="center")
            heading.subheader("当前账户", anchor=False)
            if refresh.button("刷新", icon=":material/refresh:", key="refresh_account", use_container_width=True):
                st.rerun()
            st.caption(users[actor_id] + " · " + actor_id)
            membership = snapshot["membership"]
            if membership:
                renewal, fee = st.columns(2)
                renewal.metric("自动续费", "已开启" if membership["auto_renew"] else "已关闭")
                fee.metric("会员费 / 月", f"¥{membership['fee_fen'] / 100:g}")
                st.divider()
                rights = snapshot["entitlements"]
                st.markdown("**" + rights["effective_plan_name"] + "权益**")
                if rights["period_active"]:
                    st.caption("周期结束：" + rights["period_end"][:10])
                else:
                    st.caption("原付费周期尚未生效或已结束，当前按基础版解释权益。")
                if rights["report_quota"]:
                    st.write(f"详细报告剩余 **{rights['reports_remaining']}** 次")
                    st.progress(min(1.0, max(0.0, rights['reports_used'] / rights['report_quota'])))
                    st.caption(f"本周期已用 {rights['reports_used']} / {rights['report_quota']} 次")
                else:
                    st.caption("基础版不含详细报告额度，可查看月度收支汇总。")
                st.caption("关闭续费不退还既有扣费，当期权益继续有效。")
            else:
                st.info("当前没有会员记录。")
        with progress_tab, st.container(border=False, key="service_records"):
            st.subheader("办理进度", anchor=False)
            st.caption("当前账户最近的申请与工单，最多各显示5条。")
            refunds_tab, tickets_tab = st.tabs(["退款申请", "人工工单"])
            with refunds_tab:
                if not snapshot["refunds"]:
                    st.info("暂无退款申请")
                    st.caption("提出退款申请并确认办理后，可在这里查看处理状态。")
                for refund in snapshot["refunds"]:
                    st.markdown("**" + REFUND_STATUS.get(refund["status"], refund["status"]) + "**")
                    st.caption("关联扣费：" + refund["charge_id"])
                    st.code(refund["refund_id"], language=None, wrap_lines=True)
            with tickets_tab:
                if not snapshot["tickets"]:
                    st.info("暂无人工工单")
                    st.caption("需要人工核查时，请先描述问题。创建工单不代表问题已解决。")
                for ticket in snapshot["tickets"]:
                    st.write(ticket["summary"])
                    st.caption(TICKET_STATUS.get(ticket["status"], ticket["status"]))
                    st.code(ticket["ticket_id"], language=None, wrap_lines=True)
    st.markdown('<div class="service-footnote">教学模拟服务 · 业务操作需单独确认 · 处理结果以实际记录为准</div>', unsafe_allow_html=True)
    persist_current(db_path)


if __name__ == "__main__":
    main()
