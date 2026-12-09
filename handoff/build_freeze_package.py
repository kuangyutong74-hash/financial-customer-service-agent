"""打包本轮原始证据，保留人工待评分状态。"""
import hashlib
import json
import shutil
import subprocess
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNS = {
    '开发7例': 'fe0ca4bb-be78-4f70-bd1f-d59008a06ddf',
    '诊断15例': '2868b0ec-99ba-45d4-b23a-b389055a69b3',
    '业务28例': '914fe112-517f-47ff-aa5e-caa7b5fc85bf',
}

def main():
    commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    out = ROOT / 'handoff' / ('发给B-收尾修复-' + commit[:7])
    out.mkdir(exist_ok=False)
    for label, run_id in RUNS.items():
        source = ROOT / 'runtime/evaluations' / run_id
        manifest = json.loads((source / 'manifest.json').read_text(encoding='utf-8'))
        for name, digest in manifest['source_sha256'].items():
            assert hashlib.sha256((ROOT / name).read_bytes()).hexdigest() == digest, name
        dataset = Path(manifest['dataset_path'])
        assert hashlib.sha256(dataset.read_bytes()).hexdigest() == manifest['dataset_sha256']
        results = [json.loads(p.read_text(encoding='utf-8')) for p in source.glob('*/result.json')]
        assert len(results) == {'开发7例': 7, '诊断15例': 15, '业务28例': 28}[label]
        assert all(r['auto_passed'] for r in results)
        shutil.copytree(source, out / '原始运行' / label)
        target = out / '用例' / dataset.name
        target.parent.mkdir(exist_ok=True)
        shutil.copy2(dataset, target)
        lines = ['# ' + label, '', '自动检查通过，回复请独立复核。', '']
        for result in results:
            lines += ['## ' + result['case_id'], '']
            for step in result['steps']:
                lines += [json.dumps(step['input'], ensure_ascii=False), '', step.get('reply') or '（程序事件）', '']
        (out / (label + '-对话.md')).write_text('\n'.join(lines), encoding='utf-8')
    for folder in ['app', 'tests']:
        for source in (ROOT / folder).glob('*.py'):
            target = out / '源码' / source.relative_to(ROOT)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
    shutil.copy2(ROOT / '收尾修复与冻结说明.md', out / '先读我.md')
    (out / '版本.json').write_text(json.dumps({'commit': commit, 'offline_tests': 126, 'runs': RUNS, 'manual_review': 'pending'}, ensure_ascii=False, indent=2), encoding='utf-8')
    from app.llm import read_local_config
    key = read_local_config(ROOT / '.env')['DEEPSEEK_API_KEY'].encode()
    files = [p for p in out.rglob('*') if p.is_file()]
    assert all(p.name != '.env' and key not in p.read_bytes() for p in files)
    checks = {p.relative_to(out).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    (out / 'SHA256.json').write_text(json.dumps(checks, ensure_ascii=False, indent=2), encoding='utf-8')
    with zipfile.ZipFile(out.with_suffix('.zip'), 'w', zipfile.ZIP_DEFLATED) as archive:
        for path in out.rglob('*'):
            if path.is_file():
                archive.write(path, path.relative_to(out))
    with zipfile.ZipFile(out.with_suffix('.zip')) as archive:
        assert archive.testzip() is None
    print('PACKAGE_VERIFIED ' + commit)

if __name__ == '__main__':
    main()
