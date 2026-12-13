"""只追加网页边界测试账户；已有账户不覆盖、不重置。"""
import argparse
import json
import sqlite3
from datetime import datetime
from pathlib import Path
from app.db import PROJECT_ROOT, get_connection
from app.membership import membership_defaults

DATA_PATH=PROJECT_ROOT/'evaluation/web_boundary_users.json'

def add_demo_users(db_path):
    path=Path(db_path)
    if not path.is_file(): raise ValueError('请先初始化网页数据库。')
    rows=json.loads(DATA_PATH.read_text(encoding='utf-8'))['users']
    for row in rows: membership_defaults(row)
    conn=get_connection(path)
    backup=None
    try:
        missing=any(not conn.execute('SELECT 1 FROM users WHERE user_id=?',(r['user_id'],)).fetchone() for r in rows)
        if missing:
            folder=path.parent/'backups'/('boundary-users-'+datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
            folder.mkdir(parents=True,exist_ok=False)
            backup=folder/path.name
            target=sqlite3.connect(backup)
            try: conn.backup(target)
            finally: target.close()
        inserted=[];preserved=[]
        with conn:
            conn.execute('BEGIN IMMEDIATE')
            for row in rows:
                uid,mid=row['user_id'],row['membership_id']
                user=conn.execute('SELECT 1 FROM users WHERE user_id=?',(uid,)).fetchone()
                members=conn.execute('SELECT user_id,membership_id FROM memberships WHERE user_id=? OR membership_id=?',(uid,mid)).fetchall()
                if user or members:
                    if not user or len(members)!=1 or members[0]['user_id']!=uid or members[0]['membership_id']!=mid:
                        raise ValueError('测试账户编号冲突：'+uid+'；未覆盖任何记录。')
                    preserved.append(uid)
                    continue
                conn.execute('INSERT INTO users VALUES (?,?)',(uid,row['display_name']))
                conn.execute('''INSERT INTO memberships
                    (membership_id,user_id,auto_renew,fee_fen,updated_at,plan_id,period_start,period_end,reports_used)
                    VALUES (?,?,?,?,?,?,?,?,?)''',(mid,uid,row['auto_renew'],row['fee_fen'],row['period_start'],row['plan_id'],row['period_start'],row['period_end'],row['reports_used']))
                inserted.append(uid)
        return {'inserted':inserted,'preserved':preserved,'backup':str(backup) if backup else None}
    finally: conn.close()

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db',type=Path,default=PROJECT_ROOT/'runtime/web.db')
    args=parser.parse_args()
    print(json.dumps(add_demo_users(args.db),ensure_ascii=False,indent=2))

if __name__=='__main__': main()
