import sys
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from src.utils import visit_planner as planner, chat_history as history
from src.utils import data_store

class VisitHistoryTests(unittest.TestCase):
    def test_actual_location_and_manual_override(self):
        location={'latitude':26.0,'longitude':119.0,'accuracy':12}
        rid=planner.ROUTES[0]['id']
        result=planner.plan(rid,planner.GPS_LOCATION,location)
        self.assertIn('实际定位坐标',result)
        self.assertIn('直线距离',result)
        self.assertIn('没有下一站',planner.plan(rid,planner.ROUTES[0]['stops'][-1]['spot'],location))
        self.assertIn('尚未取得',planner.plan(rid,planner.GPS_LOCATION,'{}'))
        for invalid in ('bad','[]','null','{"latitude":999,"longitude":0}',
                        '{"latitude":NaN,"longitude":0}'):
            self.assertIsNone(planner.parse_location(invalid))
        self.assertIn('已获取实际位置',planner.location_status(location))

    def test_new_history_keeps_full_text(self):
        question='长问题'*250
        answer='完整回复'*250
        with patch.object(data_store,'_append_json') as append:
            data_store.log_chat(question,answer,username='fixture')
        record=append.call_args.args[1]
        self.assertEqual(record['user_message'],question)
        self.assertEqual(record['assistant_reply'],answer)

    def test_every_route_and_current_location(self):
        for route in planner.ROUTES:
            self.assertIn(route['name'],planner.details(route['id']))
            for spot in planner.load_attractions():
                result=planner.plan(route['id'],spot['name'])
                self.assertTrue('下一站' in result)
            names=[s['spot'] for s in route['stops']]
            self.assertIn('没有下一站',planner.plan(route['id'],names[-1]))
            self.assertIn('下一站：'+names[1],planner.plan(route['id'],names[0]))
        self.assertIn('请选择',planner.plan(None,None))
        self.assertEqual(planner.distance([26,119],[26,119]),0)

    def test_history_pagination_isolation_search_and_escape(self):
        rows=[dict(id=str(i),username='alice',timestamp=f'2026-09-{i+1:02d}',user_message=f'路线 {i}',assistant_reply='<script>unsafe</script>') for i in range(23)]
        rows.append(dict(id='private',username='bob',timestamp='2026-09-29',user_message='private',assistant_reply='secret'))
        with patch.object(history,'_load_json',return_value=rows), patch.object(history,'current_account', return_value={'username':'alice','id':'alice-id'}):
            user={'username':'alice','role':'admin'}
            self.assertEqual(len(history.page(user)[0]),10)
            choices,index,label=history.page(user,index=100)
            self.assertEqual((len(choices),index),(3,2))
            self.assertEqual(len(history.page(user,'路线 22')[0]),1)
            self.assertNotIn('secret',history.detail(user,'private'))
            self.assertIn('&lt;script&gt;',history.detail(user,'22'))
            self.assertEqual(history.page(None)[0],[])

if __name__=='__main__': unittest.main(verbosity=2)
