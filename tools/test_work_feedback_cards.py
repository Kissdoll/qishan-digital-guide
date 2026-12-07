"""工作反馈卡片：分页、授权、转义、原有筛选与处理流程回归。"""
import unittest
from src.utils import user_auth as auth, data_store as store, work_feedback as work
from src.utils.work_feedback_cards import card_html, authorized_page, PAGE_SIZE


class WorkFeedbackCardsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tools.test_visitor_requirements import RequirementsTest
        cls.addClassCleanup(RequirementsTest.doClassCleanups)
        RequirementsTest.setUpClass()
        cls.demo = RequirementsTest.demo
        cls.users = {}
        for i, role in enumerate(('staff', 'developer', 'developer', 'user')):
            name = 'cards_fixture_' + role + str(i)
            auth.register(name, 'test1234', role=role, phone=str(13800918000+i),
                          email=name+'@example.com')
            cls.users[i] = auth.login(name, 'test1234')[2]

    def setUp(self):
        store._save_json('work_feedback.json', [])

    def event(self, name):
        return next(e for e in self.demo.fns.values() if e.fn and e.fn.__name__ == name)

    def create(self, count=1):
        return [work.create_ticket(self.users[0], '卡片反馈 ' + str(i+1), '功能建议',
                                   '希望保留完整内容与双向对话。', self.users[1]['id'])
                for i in range(count)]

    def test_markup_escapes_user_content(self):
        unsafe = '<script>alert("x")</script>'
        html = card_html(dict(id=unsafe, sender_username=unsafe, title=unsafe,
                              content=unsafe, category=unsafe, status=unsafe,
                              recipient_username=unsafe, created_at=unsafe, updated_at=unsafe,
                              messages=[dict(username=unsafe, content=unsafe)]), True)
        self.assertNotIn('<script>', html)
        self.assertIn('&lt;script&gt;', html)
        self.assertIn('is-selected', html)
        self.assertIn('1 条对话', html)

    def test_card_keeps_click_entry_but_drops_visible_hints(self):
        """2026-10-23 用户要求：卡片上不再出现「演示反馈」和「查看详情与对话」。

        删的只是卡片里那行可见文字和角标。展开入口是另一条透明蒙层按钮
        （.work-card-open，opacity:0 盖住整张卡片），它必须原样保留 ——
        只删字、不动交互。
        """
        ticket = dict(id='t1', sender_username='张三', title='卡片标题', content='正文',
                      category='功能建议', status='未接收', recipient_username='李四',
                      created_at='2026-10-23 09:00:00', updated_at='2026-10-23 09:00:00',
                      messages=[], is_demo=True)
        for selected in (False, True):
            html = card_html(ticket, selected)
            for gone in ('演示反馈', '查看详情与对话', '详情与对话', 'work-card-action',
                         'work-card-demo'):
                self.assertNotIn(gone, html)
            self.assertIn('data-feedback-id="t1"', html)
            self.assertIn('卡片标题', html)
            self.assertEqual('is-selected' in html, selected)
        opens = [c for c in self.demo.config['components']
                 if 'work-card-open' in (c['props'].get('elem_classes') or [])]
        self.assertEqual(len(opens), PAGE_SIZE)
        self.assertTrue(all(c['props'].get('value') for c in opens))

    def test_cards_replace_table_and_page_filtered_results(self):
        self.create(PAGE_SIZE + 2)
        workspace = self.event('workspace')
        values = workspace.fn(self.users[1], period='全部时间')
        self.assertEqual(len(values), len(workspace.outputs))
        rows = values[3]
        self.assertEqual(len(rows), PAGE_SIZE + 2)
        render = self.event('render_work_cards')
        first = render.fn(self.users[1], rows, {'page': 1}, None)
        self.assertEqual(len(first), len(render.outputs))
        self.assertEqual([first[4*i+1] for i in range(PAGE_SIZE)],
                         [r['id'] for r in rows[:PAGE_SIZE]])
        self.assertFalse(first[-2]['interactive'])
        self.assertTrue(first[-1]['interactive'])
        page = self.event('work_card_next').fn(self.users[1], rows, {'page': 1})
        last = render.fn(self.users[1], rows, page, rows[-1]['id'])
        self.assertEqual(last[1], rows[PAGE_SIZE]['id'])
        self.assertFalse(last[8]['visible'])
        self.assertIn('is-selected', last[6])
        self.assertTrue(last[-2]['interactive'])
        self.assertFalse(last[-1]['interactive'])
        self.assertEqual(self.event('work_card_previous').fn(self.users[1], rows, page), {'page': 1})
        controls = {c['props'].get('elem_id'): c for c in self.demo.config['components']}
        self.assertNotIn('work-table', controls)
        self.assertFalse(controls['work-ticket-select']['props']['visible'])

    def test_refresh_uses_fresh_authorized_record_and_clears_old_account(self):
        ticket = self.create()[0]
        rows = work.list_tickets(self.users[1])
        work.send_message(self.users[1], ticket, '开发者已接收，稍后处理。')
        current, total, page, pages = authorized_page(self.users[1], rows, {'page': 99})
        self.assertEqual((total, page, pages), (1, 1, 1))
        self.assertEqual(current[0]['status'], '处理中')
        self.assertEqual(len(current[0]['messages']), 1)
        self.assertEqual(authorized_page(self.users[2], rows)[0], [])
        cleared = self.event('render_work_cards').fn(self.users[2], rows, {'page': 1}, ticket)
        self.assertFalse(cleared[0]['visible'])
        self.assertEqual(cleared[2], '')
        self.assertTrue(cleared[-4]['visible'])
        with self.assertRaises(PermissionError):
            authorized_page(self.users[3], rows)

    def test_select_reply_and_process_keep_details_and_cards_consistent(self):
        ticket = self.create()[0]
        select = self.event('select_work_card')
        self.assertIsNone(select.fn(self.users[1], ticket, [])['value'])
        self.assertIsNone(select.fn(self.users[2], ticket, [ticket])['value'])
        self.assertEqual(select.fn(self.users[1], ticket, [ticket])['value'], ticket)
        opened = self.event('open_ticket').fn(self.users[1], ticket)
        self.assertTrue(opened[0]['visible'])
        self.assertIn('希望保留完整内容', opened[1])
        self.assertTrue(opened[2]['visible'])
        reply_event = self.event('reply_ticket')
        replied = reply_event.fn(self.users[1], ticket, '正在检查。', '全部', period='全部时间')
        self.assertEqual(len(replied), len(reply_event.outputs))
        self.assertIn('消息已发送', replied[0])
        # reply outputs are notice + reply + the existing workspace outputs.
        self.assertEqual(replied[5][0]['status'], '处理中')
        rendered = self.event('render_work_cards').fn(self.users[1], replied[5], {'page':1}, ticket)
        self.assertIn('正在检查。', rendered[2])
        self.assertIn('处理中', rendered[2])
        resolve = self.event('resolve_ticket')
        resolved = resolve.fn(self.users[1], ticket, '全部', period='全部时间')
        self.assertEqual(len(resolved), len(resolve.outputs))
        self.assertEqual(resolved[4][0]['status'], '已处理')
        # Existing status filter still applies; an empty filtered list clears details and cards.
        filtered = self.event('workspace').fn(self.users[1], '未接收', ticket, period='全部时间')
        self.assertEqual(filtered[3], [])
        self.assertFalse(filtered[5]['visible'])
        self.assertEqual(filtered[15], {'page':1})


if __name__ == '__main__':
    unittest.main()
