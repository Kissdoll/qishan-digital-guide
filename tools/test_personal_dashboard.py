"""新主页使用真实账号数据与既有权限，不展示模板演示数据。"""
import re
import unittest
from tools.test_personal_center import PersonalCenterTests
from src.utils import personal_home as home, user_auth as auth, data_store as store, work_feedback as work

class PersonalDashboardTests(unittest.TestCase):
    setUp=PersonalCenterTests.setUp

    def test_dashboard_counts_only_current_identity_and_no_demo_metrics(self):
        alice,bob=self.users['alice'],self.users['bob']
        for user in (alice,bob,bob):
            store.log_chat('讲解问题','回答',username=user['username'],user_id=user['id'])
            store.save_feedback('',5,'建议',username=user['username'],user_id=user['id'])
        html=home.home_html(alice)
        values=re.findall(r'class="v">(\d+)<i>',html)
        self.assertEqual(values,['1','1'])
        self.assertNotIn('累计学习 42 分钟',html)
        self.assertNotIn('产品开发部',html)
        self.assertNotIn('data-personal-action="work"',html)
        self.assertNotIn('data-personal-action="volunteer"',html)
        for entry in ('history','feedback','edit','prefs','privacy','suggest'):
            self.assertIn('data-personal-panel="'+entry+'"',html)

    def test_work_stat_counts_respect_existing_recipient_scope(self):
        worker,builder,manager=self.users['worker'],self.users['builder'],self.users['manager']
        one=work.create_ticket(worker,'收件一','功能建议','说明',builder['id'])
        work.create_ticket(worker,'另一个收件者','功能建议','说明',manager['id'])
        work.change_status(builder,one,'处理中')
        html=home.home_html(builder)
        self.assertIn('工作反馈收件',html)
        self.assertIn('data-personal-action="work"',html)
        stats=re.findall(r'<div class="st \w+"><b>(\d+)</b>',html)
        self.assertEqual(stats,['0','1','0'])
        self.assertNotIn('另一个收件者',html)

    def test_volunteer_entry_and_invalid_session(self):
        auth.register('volunteer','test1234','volunteer','13800002999','volunteer@example.com')
        user=auth.login('volunteer','test1234')[2]
        html=home.home_html(user)
        self.assertIn('data-personal-panel="volunteer"',html)
        self.assertIn('data-personal-action="volunteer"',html)
        self.assertNotIn('data-personal-action="work"',html)
        with self.assertRaises(PermissionError):
            home.home_html(dict(user,id='old-session'))

if __name__=='__main__':unittest.main(verbosity=2)

