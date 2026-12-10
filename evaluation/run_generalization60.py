"""在独立源码快照中运行冻结评测；不改当前检出、不自动重试失败。"""
import argparse
import hashlib
import json
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--snapshot',type=Path,required=True)
    parser.add_argument('--cases',type=Path,required=True)
    parser.add_argument('--output',type=Path,help='另存反馈后复测，禁止覆盖已有目录')
    args=parser.parse_args()
    snapshot=args.snapshot.resolve()
    sys.path.insert(0,str(snapshot))
    from app import evaluate as ev
    from app.llm import DeepSeekClient
    cases=[json.loads(l) for l in args.cases.read_text(encoding='utf-8').splitlines() if l.strip()]
    freeze=json.loads(args.cases.with_name('generalization60-freeze.json').read_text(encoding='utf-8'))
    assert hashlib.sha256(args.cases.read_bytes()).hexdigest()==freeze['dataset_sha256']
    out=args.output.resolve() if args.output else snapshot/'runtime/generalization60'
    out.mkdir(parents=True,exist_ok=False)
    original_init=ev.EvaluationEnvironment.__init__
    def fixed_init(self):
        original_init(self)
        self.current_time=datetime.fromisoformat(freeze['clock'])
    client=DeepSeekClient()
    manifest={'snapshot':str(snapshot),'dataset':freeze,'requested_model':client.model,'prompt_version':ev.PROMPT_VERSION,'source_sha256':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (snapshot/'app').glob('*.py')},'started_at':datetime.now().isoformat(),'note':'开发者自建泛化评测；人工评分保持待复核；不自动补跑'}
    ev.save_json(out/'manifest.json',manifest)
    results=[]
    with patch.object(ev.EvaluationEnvironment,'__init__',fixed_init):
        for i,case in enumerate(cases,1):
            print(f"{snapshot.name} {i}/60 {case['case_id']}",flush=True)
            result=ev.run_case(case,out,client)
            results.append(result)
            with (out/'manual_review.jsonl').open('a',encoding='utf-8') as f:
                f.write(json.dumps({'case_id':case['case_id'],'result_path':result['trace_path'],'dialogue_results':result['dialogue_results']},ensure_ascii=False)+'\n')
            summary={'completed':len(results),'planned':60,'auto_passed':sum(r['auto_passed'] for r in results),'manual_pending':len(results),'tool_calls':sum(r['tool_calls'] for r in results),'median_ms':statistics.median(r['latency_ms'] for r in results),'network_failures':sum(any(s.get('error')=='MODEL_ERROR' for s in r['steps']) for r in results)}
            ev.save_json(out/'summary.json',summary)
            if summary['network_failures']:
                print('STOP_MODEL_ERROR_EVIDENCE_PRESERVED',flush=True)
                return 2
    print(json.dumps(summary),flush=True)
    return 0

if __name__=='__main__': raise SystemExit(main())
