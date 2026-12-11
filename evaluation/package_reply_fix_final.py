"""核验源码与真实运行，白名单打包；不覆盖旧证据包。"""
import argparse
import hashlib
import json
import shutil
import subprocess
import zipfile
from pathlib import Path
from app.evaluate import check_expected
from app.llm import read_local_config

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--run60', type=Path, default=ROOT/'runtime/generalization60-field-clarification')
    parser.add_argument('--run28', type=Path, default=ROOT/'runtime/evaluations/6564c7c2-aff4-433f-982f-3368f0e0bbe8')
    parser.add_argument('--out', type=Path)
    parser.add_argument('--offline-tests', type=int, default=147)
    parser.add_argument('--readme', type=Path, default=ROOT/'查询汇总覆盖修复-复测说明.md')
    args = parser.parse_args()
    commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    out = args.out or ROOT/'handoff'/('发给B-查询覆盖修复-'+commit[:7])
    out.mkdir(parents=True, exist_ok=False)
    manifests = {}
    for label, source, count, cases_path in (
        ('60例反馈后复测', args.run60, 60, ROOT/'evaluation/generalization60.jsonl'),
        ('28例业务回归', args.run28, 28, None),
    ):
        manifest = json.loads((source/'manifest.json').read_text(encoding='utf-8'))
        for name, digest in manifest['source_sha256'].items():
            path = ROOT/name if '/' in name or '\\' in name else ROOT/'app'/name
            assert hashlib.sha256(path.read_bytes()).hexdigest() == digest, name
        dataset = cases_path or Path(manifest['dataset_path'])
        expected_digest = manifest.get('dataset_sha256') or manifest['dataset']['dataset_sha256']
        assert hashlib.sha256(dataset.read_bytes()).hexdigest() == expected_digest
        cases = {c['case_id']:c for c in map(json.loads, dataset.read_text(encoding='utf-8-sig').splitlines())}
        paths = sorted(source.glob('*/result.json'))
        assert len(paths) == count
        for path in paths:
            result = json.loads(path.read_text(encoding='utf-8'))
            assert result['auto_passed']
            assert all(a['passed'] for a in check_expected(path.parent/'business.db', cases[result['case_id']]['expected']))
        shutil.copytree(source, out/'原始运行'/label)
        target = out/'最终源码/evaluation'/('business_regression28.jsonl' if count == 28 else dataset.name)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(dataset, target)
        manifests[label] = {'auto_passed':count, 'source_manifest':str(source/'manifest.json')}
        lines = ['# '+label, '', '原始回复，请按原验收项复核；自动通过不等于综合通过。', '']
        for path in paths:
            result = json.loads(path.read_text(encoding='utf-8'))
            lines += ['## '+result['case_id'], '']
            lines += ['验收项：'+c['description'] for c in result['dialogue_results']]
            for step in result['steps']:
                lines += ['', '输入：'+json.dumps(step['input'], ensure_ascii=False), '', step.get('reply') or '（程序事件）', '']
        (out/(label+'-逐例回复.md')).write_text('\n'.join(lines), encoding='utf-8')
    for folder in ('app', 'tests'):
        for path in (ROOT/folder).glob('*.py'):
            target = out/'最终源码'/path.relative_to(ROOT)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
    for name in ('plans.json', 'policies.json', 'fixtures.json', 'generalization60-freeze.json', 'run_generalization60.py'):
        shutil.copy2(ROOT/'evaluation'/name, out/'最终源码/evaluation'/name)
    for name in ('README.md', 'requirements.txt', '.env.example'):
        if (ROOT/name).exists():
            shutil.copy2(ROOT/name, out/'最终源码'/name)
    shutil.copy2(args.readme, out/'先读我.md')
    review = args.run60/'AI重点复核.jsonl'
    if review.exists():
        shutil.copy2(review, out/review.name)
    (out/'版本与验证范围.json').write_text(json.dumps({
        'base_commit':commit,
        'tracked_worktree_changes':subprocess.check_output(['git', 'diff', '--name-only', 'HEAD'], cwd=ROOT).decode('utf-8').splitlines(),
        'source_identity':'以两组manifest中的源码SHA256及包内源码为准；存在工作区改动时base_commit不代表本次全部源码',
        'offline_tests':args.offline_tests, 'runs':manifests,
        'combined_review':'仅重点AI复核；完整人工评分仍待B确认',
        'label':'60例反馈后的改进复测；非新的独立盲测',
    }, ensure_ascii=False, indent=2), encoding='utf-8')
    key = read_local_config(ROOT/'.env')['DEEPSEEK_API_KEY'].encode()
    files = [p for p in out.rglob('*') if p.is_file()]
    assert key and all(p.name != '.env' and key not in p.read_bytes() for p in files)
    (out/'SHA256.json').write_text(json.dumps({p.relative_to(out).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in files}, ensure_ascii=False, indent=2), encoding='utf-8')
    with zipfile.ZipFile(out.with_suffix('.zip'), 'w', zipfile.ZIP_DEFLATED) as archive:
        for path in out.rglob('*'):
            if path.is_file():
                archive.write(path, path.relative_to(out))
    with zipfile.ZipFile(out.with_suffix('.zip')) as archive:
        assert archive.testzip() is None
    print('SOURCE_DATA_88_DATABASES_AND_SAFE_PACKAGE_VERIFIED '+commit)


if __name__ == '__main__':
    main()
