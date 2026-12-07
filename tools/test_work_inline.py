"""工作反馈的逐条展开、处理操作及最近十天示例数据验证。"""
import json
import unittest
from collections import Counter
from pathlib import Path
from src.utils import user_auth as auth, data_store as store, work_feedback as work

class WorkInlineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tools.test_visitor_requirements import RequirementsTest
        cls.addClassCleanup(RequirementsTest.doClassCleanups)
        RequirementsTest.setUpClass()
        cls.demo=RequirementsTest.demo
        cls.users={}
        for i,role in enumerate(('staff','developer')):
            name='inline_'+role
            auth.register(name,'test1234',role=role,phone=str(13800919870+i),email=name+'@example.com')
            cls.users[role]=auth.login(name,'test1234')[2]
    def event(self,name):
        return next(e for e in self.demo.fns.values() if e.fn and e.fn.__name__==name)
    def setUp(self):
        store._save_json('work_feedback.json',[])
    def test_inline_detail_belongs_to_its_card_and_toggle_closes(self):
        ticket=work.create_ticket(self.users['staff'],'卡片详情验证','功能建议','完整内容保留',self.users['developer']['id'])
        rows=work.list_tickets(self.users['developer'])
        render=self.event('render_work_cards')
        opened=render.fn(self.users['developer'],rows,{'page':1},ticket)
        self.assertTrue(opened[40]['visible'])
        self.assertIn('完整内容保留',opened[41])
        self.assertTrue(opened[42]['visible'])
        self.assertTrue(opened[43]['interactive'])
        self.assertFalse(opened[47]['visible'])
        self.assertIsNone(self.event('select_work_card').fn(self.users['developer'],ticket,[ticket],ticket)['value'])
        # 在布局树验证详情是记录的子节点，不能只有外观上靠近。
        by_id={c['id']:c for c in self.demo.config['components']}
        def find(node,elem):
            if by_id.get(node.get('id'),{}).get('props',{}).get('elem_id')==elem:
                return node
            for child in node.get('children',[]):
                found=find(child,elem)
                if found is not None:return found
        self.assertIsNotNone(find(find(self.demo.config['layout'],'work-card-0'),'work-inline-0'))
        controls=[c for c in self.demo.config['components'] if c['type']=='button' and c['props'].get('value')=='发送消息']
        self.assertEqual(len(controls),11)
    def test_inline_send_and_process_carry_card_id_and_keep_authorization(self):
        ticket=work.create_ticket(self.users['staff'],'消息验证','使用体验','内容',self.users['developer']['id'])
        events=[e for e in self.demo.fns.values() if e.fn and e.fn.__name__=='reply_ticket']
        self.assertEqual(len(events),11)
        event=events[1]
        # 第 2 个输入是卡片自己的 gr.State ID，而非隐藏的共享选择器。
        self.assertEqual(type(event.inputs[1]).__name__,'State')
        event.fn(self.users['developer'],ticket,'内联消息','全部',period='全部时间')
        self.assertEqual(work.get_ticket(self.users['developer'],ticket)['messages'][-1]['content'],'内联消息')
        self.assertEqual(work.get_ticket(self.users['developer'],ticket)['status'],'处理中')
    def test_enrichment_fills_missing_daily_count_and_is_idempotent(self):
        from tools.enrich_work_feedback import enrich
        root=Path(store.DATA_DIR)
        users=json.loads((root/'users.json').read_text(encoding='utf-8'))
        # 保留本用例的双方，避免其他默认开发者改变收件归属。
        users={n:r for n,r in users.items() if n in ('inline_staff','inline_developer')}
        (root/'users.json').write_text(json.dumps(users),encoding='utf-8')
        self.assertEqual(enrich(root,'2026-10-22'),30)
        records=store._load_json('work_feedback.json')
        self.assertEqual(set(Counter(r['created_at'][:10] for r in records).values()),{3})
        self.assertEqual(len(Counter(r['created_at'][:10] for r in records)),10)
        self.assertEqual(enrich(root,'2026-10-22'),0)
        self.assertEqual(len(records),30)
        # 删除一条示例后再次补充，只补缺失槽位，其余记录原样保留。
        original_ids={r['id'] for r in records}
        store._save_json('work_feedback.json',records[:-1])
        self.assertEqual(enrich(root,'2026-10-22'),1)
        self.assertEqual({r['id'] for r in store._load_json('work_feedback.json')},original_ids)
        first=work.list_tickets(self.users['developer'])
        from src.utils.work_feedback_cards import authorized_page
        self.assertEqual([len(authorized_page(self.users['developer'],first,{'page':p})[0]) for p in (1,2,3)],[10,10,10])

if __name__=='__main__':unittest.main(verbosity=2)

