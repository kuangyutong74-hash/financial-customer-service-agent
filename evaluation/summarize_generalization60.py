"""汇总真实运行，不将自动检查或AI意见冒充人工综合评分。"""
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]

def main():
    out=ROOT/'runtime/generalization-comparison'
    combined={}
    for sha in ('31ee24b','97cdbd4'):
        folder=out/sha/'runtime/generalization60'
        if not (folder/'summary.json').exists():
            combined[sha]={'status':'not_run'}
            continue
        summary=json.loads((folder/'summary.json').read_text(encoding='utf-8'))
        groups={}
        lines=['# '+sha+'：开发者自建泛化评测回复复核', '', '请逐轮检查；自动检查通过不代表回复正确。填写原manual_review.jsonl的verdict与reason。','']
        for path in sorted(folder.glob('*/result.json')):
            result=json.loads(path.read_text(encoding='utf-8'))
            group=result['case_id'].split('-')[1]
            row=groups.setdefault(group,{'completed':0,'auto_passed':0})
            row['completed']+=1
            row['auto_passed']+=bool(result['auto_passed'])
            lines += ['## '+result['case_id'],'','自动检查：'+str(result['auto_passed']),'']
            lines += ['验收项：'+c['description'] for c in result['dialogue_results']]
            for step in result['steps']:
                lines += ['', '输入：'+json.dumps(step['input'],ensure_ascii=False), '',step.get('reply') or '（程序事件）','']
                lines += ['工具：'+json.dumps([{'tool':c['request']['tool'],'arguments':c['request']['arguments'],'code':c['result'].get('code')} for c in step.get('tool_calls',[])],ensure_ascii=False)]
        (out/(sha+'-逐例回复复核.md')).write_text('\n'.join(lines),encoding='utf-8')
        combined[sha]={**summary,'groups':groups,'combined_passed':None,'manual_review':'pending'}
    (out/'自动对比汇总.json').write_text(json.dumps(combined,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(combined,ensure_ascii=True))

if __name__=='__main__': main()
