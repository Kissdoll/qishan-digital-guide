"""志愿者签到、私有调度、个人记录和 Gradio 接线回归；只用临时库。"""
import json
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from src.utils import user_auth as auth, data_store as store, volunteer_service as service
from src.utils import volunteer_ui as ui


class VolunteerServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        for obj, name, value in [(auth, 'AUTH_FILE', str(Path(self.temp.name)/'users.json')),
                                  (store, 'DATA_DIR', self.temp.name)]:
            p = patch.object(obj, name, value)
            p.start(); self.addCleanup(p.stop)
        self.users = {}
        for i, role in enumerate(('volunteer', 'volunteer', 'staff', 'staff', 'admin', 'developer', 'user')):
            name = role + str(i)
            auth.register(name, 'test1234', role, str(13800917000+i), name+'@example.com')
            self.users[i] = auth.login(name, 'test1234')[2]

    def position(self, user=None):
        user = user or self.users[0]
        return dict(latitude=25.99302, longitude=119.20857, accuracy=12,
                    timestamp=time.time()*1000, account_id=user['id'])

    def test_five_roles_and_no_volunteer_admin_access(self):
        self.assertEqual(set(auth.ROLES), {'developer','admin','staff','volunteer','user'})
        self.assertTrue(auth.can_open('volunteer', 'volunteer'))
        self.assertTrue(auth.is_backstage('volunteer'))
        for section in ('ops','console','work'):
            self.assertFalse(auth.can_open('volunteer',section))
        self.assertEqual(auth.role_label('volunteer'), '志愿者')
        for i in (2,3,5):
            self.assertTrue(auth.can_open(self.users[i]['role'], 'volunteer'))
        self.assertFalse(auth.can_open('admin', 'volunteer'))
        for action in (service.on_duty, service.contacts, ui.status_html, ui.duty_html):
            for index in (4, 5):
                with self.assertRaises(PermissionError):
                    action(self.users[index])
        self.assertNotIn(self.users[4]['id'], [r['id'] for r in service.contacts(self.users[0])])
        self.assertNotIn(self.users[5]['id'], [r['id'] for r in service.contacts(self.users[0])])
        for sender, recipient in ((0, 5), (5, 0)):
            with self.assertRaises(PermissionError):
                service.send_message(self.users[sender], self.users[recipient]['id'], '不应发送')
        self.assertEqual(service.load(service.MESSAGES), [])
        for i in (2,3,4,5,6):
            with self.assertRaises(PermissionError):
                service.check_in(self.users[i],self.position(self.users[i]))

    def test_checkin_restart_counter_checkout_and_frozen_duration(self):
        start = time.time()
        with patch.object(service.time, 'time', return_value=start):
            row = service.check_in(self.users[0], self.position())
        self.assertEqual(service.own_sessions(self.users[0])[0]['id'], row['id'])
        self.assertIsNone(row['ended_at'])
        self.assertEqual(service.elapsed(row,start+3661),3661)
        self.assertEqual(service.duration(3661),'01:01:01')
        with patch.object(service.time, 'time', return_value=start+3661):
            finished = service.check_out(self.users[0])
        self.assertEqual(finished['duration_seconds'],3661)
        self.assertEqual(service.elapsed(finished,start+7200),3661)
        self.assertEqual(len(service.own_sessions(self.users[0])),1)
        with self.assertRaises(ValueError): service.check_out(self.users[0])
        service.check_in(self.users[0],self.position())
        self.assertEqual(len(service.own_sessions(self.users[0])),2)

    def test_concurrent_duplicate_checkin_creates_one_record(self):
        def submit(_):
            try: return service.check_in(self.users[0],self.position())
            except ValueError: return None
        with ThreadPoolExecutor(max_workers=4) as pool:
            result=list(pool.map(submit,range(4)))
        self.assertEqual(sum(r is not None for r in result),1)
        self.assertEqual(len(service.load(service.SESSIONS)),1)

    def test_location_must_be_fresh_valid_and_current_account(self):
        for change in [dict(latitude=float('nan')),dict(longitude=181),dict(accuracy=-1),
                       dict(timestamp=1),dict(account_id=self.users[1]['id']),dict(error='定位权限未获得')]:
            with self.assertRaises(ValueError):
                service.check_in(self.users[0],dict(self.position(),**change))
        for raw in ('broken', '[]', '{}', None):
            with self.assertRaises(ValueError): service.check_in(self.users[0],raw)
        self.assertEqual(service.load(service.SESSIONS),[])

    def test_own_history_identity_downgrade_and_duty_privacy(self):
        row=service.check_in(self.users[0],self.position())
        self.assertEqual(service.own_sessions(self.users[1]),[])
        with self.assertRaises(PermissionError): service.on_duty(self.users[0])
        self.assertEqual(service.on_duty(self.users[2])[0]['id'],row['id'])
        auth.set_user_role(self.users[0]['username'],'user')
        with self.assertRaises(PermissionError): service.check_in(self.users[0],self.position())
        self.assertEqual(service.on_duty(self.users[2]),[])
        self.assertEqual(service.check_out(self.users[0])['id'],row['id'])
        self.assertEqual(len(service.own_sessions(self.users[0])),1)
        users=auth._load(); users[self.users[0]['username']]['id']='replacement'; auth._save(users)
        with self.assertRaises(PermissionError): service.own_sessions(self.users[0])
        self.assertEqual(service.own_sessions(dict(self.users[0],id='replacement')),[])

    def test_staff_keeps_checkin_and_checkout_history_after_volunteer_leaves_duty(self):
        first = service.check_in(self.users[0], self.position())
        ended = service.check_out(self.users[0])
        second = service.check_in(self.users[1], self.position(self.users[1]))
        records = service.attendance_records(self.users[2])
        self.assertEqual({row['id'] for row in records}, {first['id'], second['id']})
        self.assertEqual(next(row for row in records if row['id'] == first['id'])['check_out'], ended['check_out'])
        self.assertEqual(len(service.on_duty(self.users[2])), 1)
        html = ui.attendance_html(self.users[2])
        self.assertIn('签到签退记录 · 2 条', html)
        self.assertIn('已签退', html)
        self.assertIn('尚未签退', html)
        self.assertIn(self.users[0]['username'], html)
        self.assertIn(self.users[1]['username'], html)
        auth.set_user_role(self.users[0]['username'], 'user')
        self.assertEqual(len(service.attendance_records(self.users[2])), 2)

    def test_attendance_history_requires_staff_and_is_scoped_to_current_area(self):
        service.check_in(self.users[0], self.position())
        for index in (0, 1, 4, 5, 6):
            with self.assertRaises(PermissionError):
                service.attendance_records(self.users[index])
        self.assertEqual(ui.duty_html(self.users[0]), '')
        from src.utils import scenic_sites
        with scenic_sites.site_scope(scenic_sites.CAMPUS_ID):
            self.assertEqual(service.attendance_records(self.users[2]), [])
        self.assertEqual(len(service.attendance_records(self.users[2])), 1)

    def test_private_bidirectional_dispatch_isolates_other_pairs(self):
        a,b=self.users[0],self.users[2]
        service.send_message(a,b['id'],'我已到岗。')
        service.send_message(b,a['id'],'请到山门协助引导。')
        service.send_message(self.users[1],b['id'],'另一位志愿者的私有对话。')
        self.assertEqual(service.conversation(a,b['id']),service.conversation(b,a['id']))
        self.assertEqual([r['content'] for r in service.conversation(a,b['id'])],['我已到岗。','请到山门协助引导。'])
        self.assertEqual(service.conversation(self.users[3],a['id']),[])
        for user,target in [(a,self.users[1]['id']),(b,self.users[3]['id']),
                            (self.users[6],b['id']),(a,a['id']),(a,'missing')]:
            with self.assertRaises(PermissionError): service.send_message(user,target,'不应发送')
        auth.ban_user(b['username'])
        with self.assertRaises(PermissionError): service.conversation(a,b['id'])
        with self.assertRaises(PermissionError): service.conversation(b,a['id'])

    def test_content_validation_escape_and_corruption_preserved(self):
        a,b=self.users[0],self.users[2]
        for value in ('','x'*2001):
            with self.assertRaises(ValueError): service.send_message(a,b['id'],value)
        service.send_message(a,b['id'],'<script>alert(1)</script>')
        html=ui.messages_html(a,b['id'])
        self.assertNotIn('<script>',html)
        self.assertIn('&lt;script&gt;',html)
        for name,action in [(service.SESSIONS,lambda:service.check_in(a,self.position())),
                            (service.MESSAGES,lambda:service.send_message(a,b['id'],'消息'))]:
            path=Path(self.temp.name)/name;path.write_text('corrupt',encoding='utf-8')
            with self.assertRaises(RuntimeError): action()
            self.assertEqual(path.read_text(encoding='utf-8'),'corrupt')

    def test_personal_history_pagination_ownership_and_position_marker(self):
        for _ in range(12):
            service.check_in(self.users[0],self.position());service.check_out(self.users[0])
        page=ui.history_page(self.users[0])
        self.assertEqual(len(page[2]['choices']),10)
        following=ui.history_page(self.users[0],1)
        self.assertEqual(len(following[2]['choices']),2)
        self.assertTrue(page[0]['visible'])
        self.assertFalse(ui.history_page(self.users[6])[0]['visible'])
        self.assertEqual(ui.history_page(self.users[1])[2]['choices'],[])
        position=service.own_sessions(self.users[0])[0]['location']
        self.assertIn('签到位置',ui.position_map(position))
        self.assertIn('119.208570',ui.position_html(position))


class VolunteerUIIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tools.test_visitor_requirements import RequirementsTest
        cls.addClassCleanup(RequirementsTest.doClassCleanups)
        RequirementsTest.setUpClass()
        cls.demo=RequirementsTest.demo
        cls.users={}
        for i,role in enumerate(('volunteer','staff','user')):
            name='volunteer_ui_'+role
            auth.register(name,'test1234',role,str(13800916900+i),name+'@example.com')
            cls.users[role]=auth.login(name,'test1234')[2]

    def event(self,name):
        return next(e for e in self.demo.fns.values() if e.fn and e.fn.__name__==name)

    def setUp(self):
        store._save_json(service.SESSIONS,[]);store._save_json(service.MESSAGES,[])

    def test_zone_access_login_logout_and_front_tabs(self):
        access=self.event('volunteer_tab_access')
        self.assertTrue(access.fn(self.users['volunteer'])['visible'])
        self.assertTrue(access.fn(self.users['staff'])['visible'])
        self.assertFalse(access.fn(self.users['user'])['visible'])
        self.assertFalse(access.fn(None)['visible'])
        for device in ('desktop','mobile'):
            event=self.event('_submit')
            result=event.fn('volunteer_ui_volunteer','test1234',device,'login','','','')
            self.assertEqual(len(result),len(event.outputs))
            updates={getattr(c,'label',None):v for c,v in zip(event.outputs,result) if getattr(c,'label',None) in ('后台管理','运营数据','工作反馈')}
            self.assertTrue(all(not u['visible'] for u in updates.values()))
        for title in ('AI 数字导游','景区地图','游览偏好','游客评论区'):
            self.assertTrue(any(c['props'].get('label')==title for c in self.demo.config['components']))

    def test_ui_checkin_checkout_history_and_dispatch_callbacks(self):
        user=self.users['volunteer'];staff=self.users['staff']
        raw=json.dumps(dict(latitude=25.99302,longitude=119.20857,accuracy=10,timestamp=time.time()*1000,account_id=user['id']))
        event=self.event('volunteer_check_in');values=event.fn(user,raw,staff['id'],100)
        self.assertEqual(len(values),len(event.outputs))
        self.assertIn('已签到',values[0]);self.assertIn('data-volunteer-clock',values[2])
        self.assertFalse(values[3]['interactive']);self.assertTrue(values[4]['interactive'])
        send=self.event('volunteer_send');sent=send.fn(staff,user['id'],'请协助游客排队。',100)
        self.assertEqual(len(sent),len(send.outputs))
        self.assertIn('请协助游客排队。', next(value for control,value in zip(send.outputs,sent) if control.elem_id=='volunteer-messages'))
        event=self.event('volunteer_check_out');values=event.fn(user,staff['id'],100)
        self.assertEqual(len(values),len(event.outputs));self.assertIn('个人中心',values[0])
        key=service.own_sessions(user)[0]['id']
        detail=self.event('volunteer_history_detail')
        self.assertIn('志愿服务记录',detail.fn(user,key))
        self.assertEqual(detail.fn(self.users['user'],key),'')
        centre=self.event('load_center')
        from src.utils.personal_home import default_preferences
        prefs=default_preferences()
        values=centre.fn(user,prefs['avatar'],prefs['voice'],prefs['language'],prefs['route'])
        self.assertEqual(len(values),len(centre.outputs))
        self.assertIn('已完成 1 次',values[-5])
        reset=self.event('volunteer_reset').fn(None)
        self.assertEqual(reset[3],'');self.assertEqual(reset[5],'')
        self.assertFalse(any(type(c).__name__ == 'Timer' for c in self.event('volunteer_refresh').outputs))


if __name__=='__main__':
    unittest.main()
