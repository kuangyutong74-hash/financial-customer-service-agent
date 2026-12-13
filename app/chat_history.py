"""网页对话持久化，与业务库分开；按浏览器空间及模拟账户隔离。"""
import json
import secrets
import sqlite3
from datetime import datetime, timezone
from pathlib import Path


def new_workspace():
    return secrets.token_urlsafe(32)


def _connect(db_path):
    path = Path(db_path).with_suffix('.history.db')
    connection = sqlite3.connect(path, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute('''CREATE TABLE IF NOT EXISTS conversations (
        workspace TEXT NOT NULL, conversation_id TEXT NOT NULL, actor_id TEXT NOT NULL,
        title TEXT NOT NULL, session_json TEXT NOT NULL, turns_json TEXT NOT NULL,
        updated_at TEXT NOT NULL, PRIMARY KEY(workspace, conversation_id))''')
    return connection


def save(db_path, workspace, session, turns):
    title = next((t['content'][:28] for t in turns if t['role'] == 'user'), '新对话')
    connection = _connect(db_path)
    try:
        with connection:
            connection.execute('''INSERT INTO conversations VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(workspace, conversation_id) DO UPDATE SET
                title=excluded.title, session_json=excluded.session_json,
                turns_json=excluded.turns_json, updated_at=excluded.updated_at
                WHERE conversations.actor_id=excluded.actor_id''',
                (workspace, session['session_id'], session['actor_id'], title,
                 json.dumps(session, ensure_ascii=False), json.dumps(turns, ensure_ascii=False),
                 datetime.now(timezone.utc).isoformat()))
    finally:
        connection.close()


def load(db_path, workspace, conversation_id, actor_id=None):
    connection = _connect(db_path)
    try:
        row = connection.execute('SELECT * FROM conversations WHERE workspace=? AND conversation_id=?',
                                 (workspace, conversation_id)).fetchone()
        if not row or (actor_id is not None and row['actor_id'] != actor_id):
            return None
        session, turns = json.loads(row['session_json']), json.loads(row['turns_json'])
        if session['actor_id'] != row['actor_id'] or session['session_id'] != row['conversation_id']:
            return None
        return {'session': session, 'turns': turns, 'title': row['title']}
    finally:
        connection.close()


def list_conversations(db_path, workspace, actor_id):
    connection = _connect(db_path)
    try:
        return [dict(r) for r in connection.execute('''SELECT conversation_id, title, updated_at
            FROM conversations WHERE workspace=? AND actor_id=? ORDER BY updated_at DESC''',
            (workspace, actor_id))]
    finally:
        connection.close()


def export_markdown(turns):
    from app.presentation import customer_text
    return '# 账本通客服对话\n\n' + '\n\n'.join(
        ('## 用户\n\n' if t['role'] == 'user' else '## 客服\n\n') +
        (t['content'] if t['role']=='user' else customer_text(t['content'])) for t in turns)
