"""白名单打包两版评测证据；禁止包含本机.env。"""
import hashlib
import json
import shutil
import zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]

def main():
    source=ROOT/'runtime/generalization-comparison'
    out=ROOT/'handoff/开发者自建60例对比-20261210'
    out.mkdir(parents=True,exist_ok=False)
    for sha in ('31ee24b','97cdbd4'):
        snapshot=source/sha
        folder=snapshot/'runtime/generalization60'
        summary=json.loads((folder/'summary.json').read_text(encoding='utf-8'))
        assert summary['completed']==60
        manifest=json.loads((folder/'manifest.json').read_text(encoding='utf-8'))
        assert all(hashlib.sha256((snapshot/'app'/name).read_bytes()).hexdigest()==h for name,h in manifest['source_sha256'].items())
        shutil.copytree(folder,out/'原始运行'/sha)
        for path in (snapshot/'app').glob('*.py'):
            target=out/'源码快照'/sha/'app'/path.name
            target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(path,target)
        for name in ('plans.json','policies.json'):
            target=out/'源码快照'/sha/'evaluation'/name
            target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(snapshot/'evaluation'/name,target)
        shutil.copy2(source/(sha+'-逐例回复复核.md'),out/(sha+'-逐例回复复核.md'))
    for name in ('generalization60.jsonl','generalization60-freeze.json','run_generalization60.py','summarize_generalization60.py'):
        shutil.copy2(ROOT/'evaluation'/name,out/name)
    shutil.copy2(ROOT/'开发者自建60例泛化评测说明.md',out/'先读我.md')
    shutil.copy2(source/'自动对比汇总.json',out/'自动对比汇总.json')
    from app.llm import read_local_config
    key=read_local_config(ROOT/'.env')['DEEPSEEK_API_KEY'].encode()
    files=[p for p in out.rglob('*') if p.is_file()]
    assert key and all(p.name!='.env' and key not in p.read_bytes() for p in files)
    checks={p.relative_to(out).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    (out/'SHA256.json').write_text(json.dumps(checks,ensure_ascii=False,indent=2),encoding='utf-8')
    with zipfile.ZipFile(out.with_suffix('.zip'),'w',zipfile.ZIP_DEFLATED) as z:
        for path in out.rglob('*'):
            if path.is_file(): z.write(path,path.relative_to(out))
    with zipfile.ZipFile(out.with_suffix('.zip')) as z:
        assert z.testzip() is None
    print('SAFE_PACKAGE_VERIFIED')

if __name__=='__main__': main()
