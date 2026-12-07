import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from src.utils import data_store as store, scenic_sites as sites
from src.utils.scenic_flow import flow_model
from src.utils.miniprogram_demo_data import visitor_demo_data
from tools.remove_retired_spot import plan, apply


class VisitorSyncTests(unittest.TestCase):
    def test_pressure_parameters_follow_current_spot_list_and_area(self):
        site = dict(id='wanfo', spots=[dict(name='山门')])
        model = flow_model(site)
        self.assertEqual({peak['name'] for peak in model['peaks']}, {'山门'})
        self.assertEqual(model['base'], .42)
        self.assertIn('假设曲线', model['source_text'])
        self.assertTrue(model['synthetic'])
        self.assertIsNone(flow_model(dict(id='another', spots=site['spots'])))

    def test_only_public_synthetic_reviews_and_synthetic_visits_are_exported(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(store, 'DATA_DIR', folder), \
                patch.object(sites, 'active_id', return_value='wanfo'), \
                patch.object(sites, 'editable_site', return_value=dict(id='wanfo', spots=[dict(name='山门')])):
            base=dict(id='seed', public=True, source='visitor_comment_area', spot='山门', is_demo=True,
                      username='演示游客', user_id='MUST_NOT_EXPORT', rating=4.5, comment='演示内容', timestamp='2026-09-27 12:00:00')
            store._save_json('visitor_reviews.json', [base, dict(base,id='real',is_demo=False),
                dict(base,id='private',public=False), dict(base,id='removed',spot='万佛殿')])
            visit=dict(date='2026-09-27',hour=12,spot='山门',visits=42,is_demo=True)
            store._save_json('spot_visits.json', [visit, dict(visit,is_demo=False),dict(visit,spot='万佛殿'),dict(visit,visits=True)])
            output=visitor_demo_data()
            self.assertEqual(len(output['reviews']),1)
            self.assertNotIn('user_id',output['reviews'][0])
            self.assertNotIn('username',output['reviews'][0])
            self.assertNotIn('MUST_NOT_EXPORT',json.dumps(output))
            self.assertEqual(output['visits']['source_records'],1)
            self.assertEqual(output['visits']['values'][0][0][5],42)

    def test_retirement_removes_references_with_recoverable_backup(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);data=root/'data';data.mkdir()
            registry=dict(schema=1,active_id='wanfo',epoch=0,sites=[dict(id='wanfo',version=2,spots=[dict(name='万佛殿'),dict(name='山门')])])
            (data/'scenic_sites.json').write_text(json.dumps(registry,ensure_ascii=False),encoding='utf-8')
            logs=[dict(id='old',user_message='介绍万佛殿'),dict(id='keep',user_message='介绍山门')]
            (data/'chat_logs.json').write_text(json.dumps(logs,ensure_ascii=False),encoding='utf-8')
            changes,counts=plan(root,'万佛殿')
            self.assertEqual(counts['scenic_spots'],1)
            self.assertEqual(len(json.loads((data/'chat_logs.json').read_text(encoding='utf-8'))),2)
            backup=apply(root,changes)
            self.assertEqual(len(json.loads((backup/'data/chat_logs.json').read_text(encoding='utf-8'))),2)
            self.assertEqual(json.loads((data/'chat_logs.json').read_text(encoding='utf-8'))[0]['id'],'keep')
            self.assertEqual(plan(root,'万佛殿')[0],{})


if __name__=='__main__':
    unittest.main()
