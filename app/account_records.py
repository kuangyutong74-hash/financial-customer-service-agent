"""当前可信账户的业务历史；总数与展示条数分开。"""
from app.db import get_connection
import re

def list_reference(message,session):
    if re.search(r'(?<![A-Za-z0-9_-])[RT](?:\d+|-[A-Za-z0-9_-]+)|准备|创建|提交|申请',message): return None
    numbers={'一':1,'二':2,'三':3,'四':4,'五':5,'六':6,'七':7,'八':8,'九':9,'十':10}
    indices=[]
    for match in re.finditer(r'第([一二三四五六七八九十]|\d{1,2})(?:条|个|笔)',message):
        if re.search(r'不是\s*$|别看\s*$|不看\s*$|不要\s*$',message[max(0,match.start()-6):match.start()]): continue
        if re.match(r'\s*(?:先不管|不管|不用看|不要看|不看|先放|不涉及)',message[match.end():]): continue
        value=numbers.get(match[1],int(match[1]) if match[1].isdigit() else 0)
        if value not in indices: indices.append(value)
    if not indices: return None
    kind='list_tickets' if '工单' in message else 'list_refunds' if '退款' in message else session.get('last_record_list')
    if kind not in ('list_tickets','list_refunds'): return None
    context=(session.get('record_lists') or {}).get(kind) or {}
    if context.get('actor_id')!=session['actor_id']: context={}
    items=context.get('items',[])
    identifier=None
    if len(indices)==1 and 1<=indices[0]<=len(items):
        identifier=items[indices[0]-1]['ticket_id' if kind=='list_tickets' else 'refund_id']
    return {'kind':kind,'identifier':identifier,'missing_context':not context}

def list_account_records(db_path, actor_id, kind):
    if kind not in ('refunds','tickets'):
        raise ValueError('unknown record kind')
    fields=('refund_id,charge_id,status,created_at' if kind=='refunds' else 'ticket_id,category,summary,status,created_at')
    conn=get_connection(db_path)
    try:
        conn.execute('PRAGMA query_only=ON')
        total=conn.execute('SELECT COUNT(*) FROM '+kind+' WHERE user_id=?',(actor_id,)).fetchone()[0]
        rows=conn.execute('SELECT '+fields+' FROM '+kind+' WHERE user_id=? ORDER BY created_at DESC,'+('refund_id' if kind=='refunds' else 'ticket_id')+' DESC LIMIT 10',(actor_id,)).fetchall()
        return {'ok':True,'code':'OK','message':'已查询当前账户业务历史','data':{'total_count':total,'items':[dict(row) for row in rows],'display_limit':10}}
    finally: conn.close()
