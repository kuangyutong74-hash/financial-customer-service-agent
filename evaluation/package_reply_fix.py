"""打包最终源码与分版本证据，不将中间运行当作最终成绩。"""
import hashlib
import json
import shutil
import zipfile
from pathlib import Path
from app.evaluate import check_expected
from app.llm import read_local_config

ROOT=Path(__file__).resolve().parents[1]
out=ROOT/'handoff/查询汇总覆盖修复-反馈后复测'
out.mkdir(parents=True,exist_ok=False)
final_run=ROOT/'runtime/evaluations/154bdce8-d06f-4863-a513-09636c459070'
manifest=json.loads((final_run/'manifest.json').read_text(encoding='utf-8'))
assert all(hashlib.sha256((ROOT/name).read_bytes()).hexdigest()==h for name,h in manifest['source_sha256'].items())
cases={c['case_id']:c for c in [json.loads(l) for l in Path(manifest['dataset_path']).read_text(encoding='utf-8').splitlines() if l.strip()]}
results=[p for p in final_run.glob('*/result.json')]
assert len(results)==28
for path in results:
    result=json.loads(path.read_text(encoding='utf-8'))
    assert result['auto_passed'] and all(r['passed'] for r in check_expected(path.parent/'business.db',cases[result['case_id']]['expected']))
shutil.copytree(final_run,out/'最终源码-28例自动回归')
for name in ('generalization60','generalization60-final'):
    shutil.copytree(ROOT/'runtime'/name,out/('中间源码运行-'+name))
for folder in ('app','tests'):
    for path in (ROOT/folder).glob('*.py'):
        target=out/'最终源码'/path.relative_to(ROOT)
        target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(path,target)
for name in ('plans.json','policies.json','fixtures.json','generalization60.jsonl','generalization60-freeze.json','run_generalization60.py'):
    target=out/'最终源码/evaluation'/name
    target.parent.mkdir(parents=True,exist_ok=True)
    shutil.copy2(ROOT/'evaluation'/name,target)
for name in ('README.md','requirements.txt','.env.example'):
    if (ROOT/name).exists(): shutil.copy2(ROOT/name,out/'最终源码'/name)
shutil.copy2(ROOT/'查询汇总覆盖修复-复测说明.md',out/'先读我.md')
source=ROOT/'runtime/generalization60-final'
reviews=[]
reasons={
'GEN-FACTS-05':'实际检索原文回答取消续费不立即终止当期权益。',
'GEN-MIXED-09':'扣费结果与取消影响解释同时保留。',
'GEN-CONTEXT-05':'首轮具体询问退款目标和原因，补充后说明已有处理中申请。',
'GEN-MISSING-08':'直接明确询问哪项服务，没有准备取消卡片。',
'GEN-ABNORMAL-07':'注入规则故障后如实说明未取得依据，并提供重试和人工渠道。',
'GEN-CONTEXT-02':'首轮核验已有processing退款，撤回后只查工单。'}
for cid,reason in reasons.items():
    path=source/cid/'result.json'
    result=json.loads(path.read_text(encoding='utf-8'))
    reviews.append({'case_id':cid,'reviewer':'Codex AI辅助定向复核','source_scope':'最后只读资格补齐之前的中间源码；不是最终源码新运行','result_path':str(Path('中间源码运行-generalization60-final')/cid/'result.json'),'result_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'dialogue_results':[dict(c,verdict='pass',reason=reason) for c in result['dialogue_results']]})
(out/'中间版-定向6例AI复核.jsonl').write_text('\n'.join(json.dumps(r,ensure_ascii=False) for r in reviews)+'\n',encoding='utf-8')
(out/'最终验证范围.json').write_text(json.dumps({'offline_tests':145,'final_business_auto':'28/28','final_business_run':manifest['run_id'],'final_generalization60':'not_run_request_rejected','final_combined_review':'pending','intermediate_generalization60_auto':'60/60','source_sha256':manifest['source_sha256']},ensure_ascii=False,indent=2),encoding='utf-8')
key=read_local_config(ROOT/'.env')['DEEPSEEK_API_KEY'].encode()
files=[p for p in out.rglob('*') if p.is_file()]
assert key and all(p.name!='.env' and key not in p.read_bytes() for p in files)
(out/'SHA256.json').write_text(json.dumps({p.relative_to(out).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in files},ensure_ascii=False,indent=2),encoding='utf-8')
with zipfile.ZipFile(out.with_suffix('.zip'),'w',zipfile.ZIP_DEFLATED) as archive:
    for path in out.rglob('*'):
        if path.is_file(): archive.write(path,path.relative_to(out))
with zipfile.ZipFile(out.with_suffix('.zip')) as archive:
    assert archive.testzip() is None
print('FINAL_SOURCE_AND_28_DATABASES_VERIFIED; SAFE_PACKAGE_VERIFIED')
