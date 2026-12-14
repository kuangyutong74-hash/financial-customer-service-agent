import copy
import hashlib
import json
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]/'evaluation'

class AcceptanceVersionTests(unittest.TestCase):
    def test_only_three_descriptions_change_not_fixtures_or_actions(self):
        protocol=json.loads((ROOT/'acceptance-v2.json').read_text(encoding='utf-8'))
        changed=[]
        for suite,data in protocol['datasets'].items():
            source,target=ROOT/data['source'],ROOT/data['v2']
            self.assertEqual(data['source_normalized_sha256'],hashlib.sha256(source.read_bytes().replace(b'\r\n',b'\n')).hexdigest())
            self.assertEqual(data['v2_sha256'],hashlib.sha256(target.read_bytes()).hexdigest())
            read=lambda p:[json.loads(l) for l in p.read_text(encoding='utf-8-sig').splitlines() if l.strip()]
            old,new=read(source),read(target)
            self.assertEqual(data['count'],len(new))
            for a,b in zip(old,new):
                if a!=b:
                    changed.append(a['case_id'])
                    restored=copy.deepcopy(b)
                    restored['description']=a['description']
                    restored['expected']['dialogue_checks'][0]['description']=a['expected']['dialogue_checks'][0]['description']
                    self.assertEqual(a,restored)
        self.assertEqual({'BIZ-034','GEN-MISSING-01','GEN-MISSING-02'},set(changed))
