"""时间范围自动刷新及滚动窗口的记录身份回归测试，全部使用临时库。"""
import json
import unittest
from src.utils import data_store as store, user_auth as auth
from src.utils.admin_time_ranges import source_selection
class AnalyticsReviewScrollTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tools.test_visitor_requirements import RequirementsTest
        cls.addClassCleanup(RequirementsTest.doClassCleanups)
        RequirementsTest.setUpClass()
        cls.demo,cls.app=RequirementsTest.demo,RequirementsTest.app
        auth.register('range_dev','test1234',role='developer',phone='13800919988',email='range_dev@example.com')
        cls.user=auth.login('range_dev','test1234')[2]
    def event(self,name):
        return next(e for e in self.demo.fns.values() if e.fn and e.fn.__name__==name)
    def setUp(self):
        store._save_json('chat_logs.json',[
            dict(id='old',timestamp='2024-05-01 12:00:00',username='a',user_message='山门历史'),
            dict(id='new',timestamp='2024-06-03 23:59:59',username='b',user_message='天王殿建筑'),
            dict(id='legacy',date='2024-06-03',username='c',user_message='山门历史')])
        store._save_json('feedback.json',[dict(id='f',timestamp='2024-03-10 23:59:59',rating=4,comment='讲解详细')])
        store._save_json('visitor_reviews.json',[
            dict(id='r%03d'%i,timestamp='2024-06-03 12:%02d:00'%i,username='fixture',comment='山门游览体验%s'%i,
                 rating=5,public=True,source='visitor_comment_area',spot='',votes={},replies=[])
            for i in range(35)])
    def test_profile_range_anchors_chat_and_includes_last_second_and_legacy_dates(self):
        sel=source_selection(None,'chat')
        self.assertEqual((sel['start'],sel['end']),('2024-05-05','2024-06-03'))
        raw=json.dumps(dict(preset='自定义',start='2024-06-03',end='2024-06-03'))
        self.assertEqual(store.get_visitor_profile(date_range=('2024-06-03','2024-06-03'))['total_analyzed'],2)
        result=self.event('_profile_time_refresh').fn(raw,self.user)
        self.assertEqual(len(result),4)
        self.assertIn('2024-06-03',result[1])
        with self.assertRaises(PermissionError):
            self.event('_profile_time_refresh').fn(raw,None)
    def test_both_analyses_bind_input_without_report_buttons_and_preserve_ranges(self):
        components={c['id']:c for c in self.demo.config['components']}
        for name,elem in [('_profile_time_refresh','visitor-profile-time-selection'),('_analysis_time_refresh','feedback-analysis-time-selection')]:
            event=self.event(name)
            self.assertEqual(event.targets[0][1],'input')
            self.assertEqual(components[event.targets[0][0]]['props']['elem_id'],elem)
        buttons=[c['props'].get('value') for c in components.values() if c['type']=='button']
        self.assertNotIn('生成报表',buttons)
        self.assertNotIn('分析画像',buttons)
        e=self.event('_on_ops_tab_select')
        result=e.fn(None,self.user,json.dumps({'preset':'今天'}),json.dumps({'preset':'近7天'}))
        self.assertEqual(len(result),len(e.outputs))
        self.assertIn('2024-03-10',result[-2])
        self.assertIn('2024-06-03',result[-1])
    def test_scroll_reaches_last_record_and_rejects_old_filter_requests(self):
        first=self.event('first_page').fn()
        scroll=self.event('scroll_reviews')
        raw=json.dumps(dict(start=999,token=first[3]['token'],spot=''))
        last=scroll.fn(raw,first[3])
        self.assertEqual(len(last[0]),10)
        self.assertEqual(last[0][-1]['id'],'r000')
        self.assertEqual(last[3]['start'],25)
        stale=scroll.fn(raw,dict(first[3],token='new-token'))
        self.assertTrue(all(x=={'__type__':'update'} for x in stale))
        store._save_json('visitor_reviews.json',[])
        self.assertEqual(self.event('first_page').fn()[0],[])
    def test_recycled_cards_keep_draft_with_record_and_vote_correct_id(self):
        first=self.event('first_page').fn()
        render=self.event('render')
        prev=[]
        for i,item in enumerate(first[0]):
            prev.extend([item['id'],i==0,'saved-draft' if i==0 else '',''])
        cached=render.fn(first[0],self.user,*prev,{})[-1]
        # 原第 1 条移动到第 2 个控件，草稿必须跟随评论 ID。
        moved=[first[0][1],first[0][0]]+first[0][2:]
        result=render.fn(moved,self.user,*prev,cached)
        self.assertEqual(result[18],'saved-draft')
        self.assertTrue(result[15])
        last=self.event('scroll_reviews').fn(json.dumps(dict(start=25,token=first[3]['token'],spot='')),first[3])
        target=last[0][-1]['id']
        self.event('_vote_up').fn(target,self.user,last[3])
        self.assertEqual(store.get_feedback_detail(target)['votes']['range_dev'],'up')
        self.assertEqual(store.get_feedback_detail(first[0][0]['id'])['votes'],{})
        reset=render.fn(moved,None)
        self.assertEqual(reset[18],'')
if __name__=='__main__':
    unittest.main(verbosity=2)

