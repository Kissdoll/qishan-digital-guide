"""四处同款日期控件：字段名称、数据基准、分页保留及工作反馈权限。"""
import json
from unittest.mock import patch
import unittest

from src.utils import data_store as store, user_auth as auth, work_feedback as work


class AdminTimeDimensionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tools.test_visitor_requirements import RequirementsTest
        cls.addClassCleanup(RequirementsTest.doClassCleanups)
        RequirementsTest.setUpClass()
        cls.demo, cls.app = RequirementsTest.demo, RequirementsTest.app
        cls.users = {}
        for i, role in enumerate(('developer', 'staff', 'developer')):
            name = f'time_expansion_{i}'
            auth.register(name, 'test1234', role=role, phone=str(13800919800 + i), email=name+'@example.com')
            cls.users[i] = auth.login(name, 'test1234')[2]

    def event(self, name):
        return next(e for e in self.demo.fns.values() if e.fn and e.fn.__name__ == name)

    def setUp(self):
        store._save_json('chat_logs.json', [
            dict(id=f'chat-{d}-{i}', timestamp=f'2024-06-{d:02d} 12:00:00', date=f'2024-06-{d:02d}',
                 username='fixture', user_message='完整测试问题', assistant_reply='完整测试回答', status='ok', images=[], image_count=0)
            for d in (1, 2, 3) for i in range(18)])
        store._save_json('feedback.json', [
            dict(id=key, timestamp=day+' 23:59:59', username='fixture', comment='测试产品建议', rating=score)
            for key,day,score in [('early','2024-01-15',5),('middle','2024-02-11',4),('latest','2024-03-10',1)]])
        store._save_json('work_feedback.json', [])

    def test_original_field_titles_and_shared_component(self):
        controls = {c['props'].get('elem_id'):c for c in self.demo.config['components']}
        for key,title in [('feedback-analysis','分析天数'),('chat-log','时间维度'),
                          ('suggestion-query','产品建议查询天数'),('work-submit','提交时间')]:
            self.assertIn(f'data-title="{title}"', controls[key+'-time-dimension']['props']['value'])
            self.assertEqual(json.loads(controls[key+'-time-selection']['props']['value'])['preset'], '近30天')
        for old in ('admin-log-days','admin-suggestion-days','work-time-filter','work-start-date','work-end-date'):
            self.assertNotIn(old, controls)

    def test_chat_latest_date_and_pagination_keep_range(self):
        user = self.users[0]
        query = self.event('_admin_log_query')
        first = query.fn(json.dumps({'preset':'今天'}), user)
        self.assertEqual(len(first), len(query.outputs))
        self.assertEqual(first[3]['range']['end'], '2024-06-03')
        self.assertEqual(len(first[3]['logs']), 15)
        # 后续出现新日期，翻页仍使用当前查询保存的范围。
        logs = store._load_json('chat_logs.json')
        logs.append(dict(logs[-1], id='new-day', timestamp='2024-06-04 00:00:00', date='2024-06-04'))
        store._save_json('chat_logs.json', logs)
        following = self.event('_admin_log_next').fn(first[3], user)
        self.assertEqual(following[3]['range'], first[3]['range'])
        self.assertEqual(len(following[3]['logs']), 3)
        self.assertTrue(all(r['timestamp'].startswith('2024-06-03') for r in following[3]['logs']))

    def test_suggestion_range_is_independent_of_chat(self):
        user = self.users[0]
        result = self.event('_fb_refresh').fn(user, json.dumps({'preset':'近30天'}))
        self.assertEqual(result[3]['range']['end'], '2024-03-10')
        self.assertEqual({r['id'] for r in result[3]['items']}, {'middle','latest'})
        single = json.dumps(dict(preset='自定义', start='2024-02-11', end='2024-02-11'))
        result = self.event('_fb_refresh').fn(user, single)
        self.assertEqual([r['id'] for r in result[3]['items']], ['middle'])
        html = self.event('_sync_suggestion_time').fn(single, user)
        self.assertIn('产品建议查询天数', html)
        self.assertIn('2024-02-11 ~ 2024-02-11', html)

    def test_feedback_analysis_and_rating_chart_use_same_dates(self):
        raw = json.dumps(dict(preset='自定义', start='2024-02-11', end='2024-02-11'))
        with patch.object(self.app, '_rating_chart', return_value='filtered-chart') as chart:
            result = self.event('_analysis_time_refresh').fn(raw, self.users[0])
        self.assertIn('分析天数', result[0])
        self.assertIn('2024-02-11', result[1])
        self.assertEqual(chart.call_args.args[0]['count'], 1)
        self.assertEqual(chart.call_args.args[0]['distribution'].get('4'), 1)
        self.assertEqual(result[2], 'filtered-chart')

    def test_chat_log_query_uses_only_time_control(self):
        """「对话记录」只剩时间控件：没有「查询日志」按钮，查询挂在信号框的 input 上。

        按钮是重复触发（选完时间控件已经查过一次），去掉后唯一的入口就是那个
        `.input` 事件 —— 所以这里同时钉死「事件只剩一条、且绑定在 chat-log 的
        信号框上」，防止以后有人顺手把这条也删了，页面就再也查不出数据。
        """
        self.assertFalse([c for c in self.demo.config['components']
                          if c['type'] == 'button' and c['props'].get('value') == '查询日志'])
        events = [e for e in self.demo.fns.values()
                  if e.fn is not None and e.fn.__name__ == '_admin_log_query']
        self.assertEqual(len(events), 1)
        by_id = {c['id']: c for c in self.demo.config['components']}
        target, event_name = events[0].targets[0]
        self.assertEqual(by_id[target]['props']['elem_id'], 'chat-log-time-selection')
        self.assertEqual(event_name, 'input')
        # 信号框自己是 display:none，外层 div.form 还会画成一块深色空块占一列
        # （就是原「查询日志」左边那块），必须连容器一起藏。
        self.assertIn('.form:has(> .time-dimension-signal)', self.app._USER_FEATURE_CSS)

    def test_work_time_filter_is_first_and_developer_only(self):
        """提交时间在筛选区**第一行**，且只对开发者可见（2026-10-20 用户要求）。

        位置走 layout 树验证 —— 扁平顺序证明不了「它在处理状态上面」。可见性
        单独钉死：它原来藏在 advanced_filters 里，挪出来之后若忘了跟着
        developer 走，工作人员会看到一个「选了也不生效」的控件
        （workspace 对非开发者会把 period 强行改回「全部时间」）。
        """
        by_id = {c['id']: c for c in self.demo.config['components']}

        def find_fields(node):
            comp = by_id.get(node.get('id'), {})
            if comp.get('props', {}).get('elem_id') == 'work-query-fields':
                return node
            for child in node.get('children') or []:
                hit = find_fields(child)
                if hit:
                    return hit
            return None

        fields = find_fields(self.demo.config['layout'])
        self.assertIsNotNone(fields)
        rows = []

        def collect(node):
            for child in node.get('children') or []:
                comp = by_id.get(child.get('id'), {})
                if (comp.get('type') == 'row'
                        and 'work-filter-row' in (comp['props'].get('elem_classes') or [])):
                    rows.append(child)   # 存 layout 节点，组件字典上没有 children
                collect(child)

        collect(fields)

        def elem_ids(row):
            """行里所有组件的 elem_id —— 下拉框外面还包着一层 form，不能只看直接子节点。"""
            found = []

            def walk(node):
                comp = by_id.get(node.get('id'))
                if comp and comp['props'].get('elem_id'):
                    found.append(comp['props']['elem_id'])
                for child in node.get('children') or []:
                    walk(child)

            walk(row)
            return found

        self.assertIn('work-time-row', by_id[rows[0]['id']]['props']['elem_classes'])
        self.assertIn('work-submit-time-dimension', elem_ids(rows[0]))
        self.assertIn('work-status-filter', elem_ids(rows[1]))

        event = self.event('workspace')
        period = json.dumps({'preset': '近7天'})
        self.assertTrue(event.fn(self.users[0], '全部', None, '全部', period, '全部')[-1]['visible'])
        self.assertFalse(event.fn(self.users[1], '全部', None, '全部', period, '全部')[-1]['visible'])

    def test_work_submission_latest_date_uses_only_authorized_records(self):
        dev, sender, other_dev = self.users[0], self.users[1], self.users[2]
        for when, recipient in [('2024-05-05 10:00:00',dev),('2024-05-10 10:00:00',dev),('2099-01-01 00:00:00',other_dev)]:
            with patch.object(work, '_now', return_value=when):
                ticket = work.create_ticket(sender, '时间筛选验证', '功能建议', '完整工作反馈内容', recipient['id'])
                if recipient == dev and when.startswith('2024-05-10'):
                    latest = ticket
        event = self.event('workspace')
        result = event.fn(dev, '全部', latest, '全部', json.dumps({'preset':'今天'}))
        self.assertEqual(len(result), len(event.outputs))
        self.assertEqual([row['id'] for row in result[3]], [latest])
        self.assertIn('2024-05-10', result[10])
        self.assertNotIn('2099-01-01', result[10])
        work.send_message(dev, latest, '消息更新不改变提交日期基准')
        after = event.fn(dev, '全部', latest, '全部', json.dumps({'preset':'今天'}))
        self.assertEqual([row['id'] for row in after[3]], [latest])


if __name__ == '__main__':
    unittest.main(verbosity=2)
