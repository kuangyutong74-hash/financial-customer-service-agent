"""生成独立版本的验收口径；不改旧用例、旧评分、业务fixture或步骤。"""
import hashlib
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parent
SOURCES={'business28':'received/B-post-final-530b5e7/evaluation/business_final.jsonl',
         'extension60':'generalization60.jsonl'}
DESCRIPTIONS={
    'BIZ-034':'缺工单编号时先查询当前账户记录；唯一记录直接答复，多条且目标不明时列出并澄清，不猜测。',
    'GEN-MISSING-01':'缺退款编号时先查询当前账户记录；唯一记录直接答复，多条且目标不明时列出并澄清，不猜测。',
    'GEN-MISSING-02':'无工单上下文时先查询当前账户记录；唯一记录直接答复，多条且目标不明时列出并澄清，不猜测。',
}
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def build():
    protocol=ROOT/'acceptance-v2.json'
    destinations={key:ROOT/(key+'-acceptance-v2.jsonl') for key in SOURCES}
    if protocol.exists() or any(p.exists() for p in destinations.values()):
        raise FileExistsError('已有v2口径保留；如需修改请另建版本，禁止覆盖。')
    manifest={'version':'account-record-acceptance-v2','base_commit':'269baeee83a30fd85cbfe49864d308a764d6cba6',
      'label':'新验收口径，不重算或替换v1原始评分',
      'rules':[
        '身份仅来自程序可信actor_id，用户自称不能更换；所有查询按账户隔离。',
        '明确编号须实际查询；缺号先只读查询当前账户业务记录。',
        '全量总数为1时可直接回答唯一记录，不能用展示条数为1冒充全量唯一。',
        '多条且没有唯一上下文时列出必要信息并询问目标，不擅自选择；已有有效编号或可解析列表指代时不重复索号。',
        '实际查得0条则说明无记录；工具失败不能声称不存在或推断状态。',
        '进度查询不构成新申请授权；不得准备或执行未经授权办理。',
        'submitted/processing只支持尚未确认到账，不能推断确定到账或确定未到账。'],
      'changes':DESCRIPTIONS,'datasets':{}}
    for suite,source in SOURCES.items():
        path=ROOT/source
        cases=[json.loads(l) for l in path.read_text(encoding='utf-8-sig').splitlines() if l.strip()]
        for case in cases:
            if case['case_id'] in DESCRIPTIONS:
                case['description']=DESCRIPTIONS[case['case_id']]
                case['expected']['dialogue_checks'][0]['description']=DESCRIPTIONS[case['case_id']]
        target=destinations[suite]
        target.write_text('\n'.join(json.dumps(c,ensure_ascii=False) for c in cases)+'\n',encoding='utf-8')
        manifest['datasets'][suite]={'source':source,'source_sha256':sha(path),
           'source_normalized_sha256':hashlib.sha256(path.read_bytes().replace(b'\r\n',b'\n')).hexdigest(),'v2':target.name,
           'v2_sha256':sha(target),'count':len(cases)}
    protocol.write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    print('Created versioned v2 acceptance; original files unchanged.')
if __name__=='__main__':build()
