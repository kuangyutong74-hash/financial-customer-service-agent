"""保留原包，附加AI评分及逐例扣分证据。"""
import hashlib
import json
import zipfile
from pathlib import Path
from app.llm import read_local_config

ROOT=Path(__file__).resolve().parents[1]
folder=ROOT/'runtime/generalization-comparison/AI辅助复核'
lines=['# 逐例扣分证据（AI辅助）','']
for version in ('31ee24b','97cdbd4'):
    rows=[json.loads(l) for l in (folder/(version+'-AI评分.jsonl')).read_text(encoding='utf-8').splitlines()]
    for row in rows:
        if row['ai_combined_passed']:
            continue
        lines += ['## '+version+' / '+row['case_id'],'']
        lines += [c['reason'] for c in row['dialogue_results'] if c['verdict']=='fail']
        result=json.loads((ROOT/row['result_path']).read_text(encoding='utf-8'))
        for i,step in enumerate(result['steps'],1):
            lines += ['', '第'+str(i)+'步输入：'+json.dumps(step['input'],ensure_ascii=False),'',step.get('reply') or '程序事件','']
(folder/'逐例扣分证据.md').write_text('\n'.join(lines),encoding='utf-8')
key=read_local_config(ROOT/'.env')['DEEPSEEK_API_KEY'].encode()
extra=[p for p in folder.glob('*') if p.name!='复核文件SHA256.json']+[ROOT/'开发者60例-AI复核结论.md',ROOT/'evaluation/review_generalization60_ai.py']
assert key and all(key not in p.read_bytes() for p in extra)
checks={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in extra}
(folder/'复核文件SHA256.json').write_text(json.dumps(checks,ensure_ascii=False,indent=2),encoding='utf-8')
extra.append(folder/'复核文件SHA256.json')
source=ROOT/'handoff/开发者自建60例对比-20261210.zip'
target=ROOT/'handoff/开发者自建60例-AI复核-20261210.zip'
with zipfile.ZipFile(source) as original, zipfile.ZipFile(target,'w',zipfile.ZIP_DEFLATED) as archive:
    for item in original.infolist():
        archive.writestr(item,original.read(item.filename))
    for path in extra:
        archive.write(path,'AI辅助复核/'+path.name)
with zipfile.ZipFile(target) as archive:
    assert archive.testzip() is None
    assert all(Path(n).name!='.env' and key not in archive.read(n) for n in archive.namelist())
print('AI_REVIEW_PACKAGE_VERIFIED')
