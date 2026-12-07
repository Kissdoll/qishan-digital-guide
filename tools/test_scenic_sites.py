"""Isolated service-area switching, content and storage regression tests."""
import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.utils import scenic_sites as sites, scenic_admin, scenic_map_data, scenic_facts
from src.utils import route_store, recommendation as rec, user_auth as auth, data_store as store, user_profile
from src.utils import visit_planner, work_feedback, volunteer_service, review_moderation, admin_records


class ScenicSitesTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='scenic-sites-test-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        patches = [(sites, 'FILE', self.root / 'sites.json'),
                   (auth, 'AUTH_FILE', str(self.root / 'users.json')),
                   (store, 'DATA_DIR', str(self.root)), (user_profile, 'DATA_DIR', str(self.root)),
                   (scenic_admin, 'CONTENT_FILE', self.root / 'scenic_content.json'),
                   (scenic_admin, 'HEAT_FILE', self.root / 'heat.json'),
                   (route_store, 'FILE', self.root / 'tour_routes.json')]
        for module, key, value in patches:
            mock = patch.object(module, key, value)
            mock.start()
            self.addCleanup(mock.stop)
        self.users = {}
        for index, role in enumerate(('developer', 'admin', 'staff', 'volunteer', 'user')):
            auth.register('sites_' + role, 'test1234', role=role, phone=str(13800820000 + index), email=role + '@example.com')
            self.users[role] = auth.login('sites_' + role, 'test1234')[2]

    def test_seed_keeps_original_active_and_unknown_campus_data_empty(self):
        self.assertEqual(sites.active_id(), sites.LEGACY_ID)
        self.assertFalse(sites.FILE.exists())
        self.assertEqual(len(sites.list_sites()), 2)
        campus = sites.get_site(sites.CAMPUS_ID)
        self.assertEqual(campus['name'], '福建师范大学旗山校区')
        self.assertIn('乌龙江中大道18号', campus['address'])
        for field in ('opening', 'tickets', 'transport', 'contact', 'guide_image'):
            self.assertEqual(campus[field], '')
        self.assertTrue(all(s['geo'] is None and s['px'] is None for s in campus['spots']))
        self.assertEqual({s['name'] for s in campus['spots']}, {'又玄图书馆', '钟楼', '星雨湖'})

    def test_only_current_developer_can_save_or_activate(self):
        campus = sites.get_site(sites.CAMPUS_ID)
        for role in ('admin', 'staff', 'volunteer', 'user'):
            forged = dict(self.users[role], role='developer')
            with self.assertRaises(PermissionError):
                sites.activate_site(forged, campus['id'])
            with self.assertRaises(PermissionError):
                sites.save_site(forged, campus['id'], campus, 0)
        auth.ban_user(self.users['developer']['username'])
        with self.assertRaises(PermissionError):
            sites.activate_site(self.users['developer'], campus['id'])
        self.assertFalse(sites.FILE.exists())

    def test_create_edit_and_publish_persist_and_detect_stale_edits(self):
        fields = dict(name='测试服务园区', intro='', address='', opening='', tickets='', transport='', contact='', knowledge='')
        created = sites.save_site(self.users['developer'], '', fields)
        self.assertEqual(sites.active_id(), sites.LEGACY_ID)
        saved = sites.save_site(self.users['developer'], created['id'], dict(created, intro='新增的园区简介'), created['version'])
        with self.assertRaises(ValueError):
            sites.save_site(self.users['developer'], created['id'], created, created['version'])
        sites.activate_site(self.users['developer'], created['id'])
        state = json.loads(sites.FILE.read_text(encoding='utf-8'))
        self.assertEqual(state['active_id'], saved['id'])
        with self.assertRaises(ValueError):
            sites.activate_site(self.users['developer'], '../outside')

    def test_switch_changes_guide_and_routes_without_temple_leaks(self):
        original = copy.deepcopy(route_store.list_routes())
        sites.activate_site(self.users['developer'], sites.CAMPUS_ID)
        self.assertEqual(route_store.list_routes(), [])
        self.assertEqual(rec.current_preferences(), [])
        self.assertEqual(rec.detect_routes('怎么逛'), [])
        self.assertEqual(rec.detect_routes('佛教文化深度游怎么走'), [])
        self.assertEqual(set(scenic_map_data.attraction_names()), {'又玄图书馆', '钟楼', '星雨湖'})
        prompt = scenic_facts.get_scenic_facts_prompt() + scenic_facts.get_scenic_tail_guard()
        self.assertIn('又玄图书馆', prompt)
        self.assertNotIn('旗山万佛寺', prompt)
        self.assertNotIn('七如来', prompt)
        self.assertTrue(all('寺' not in r['name'] for r in rec.get_recommendations([('历史文化', 1)])))
        sites.activate_site(self.users['developer'], sites.LEGACY_ID)
        self.assertEqual(route_store.list_routes(), original)
        self.assertIn('山门', scenic_map_data.attraction_names())

    def test_chat_feedback_reviews_work_and_volunteer_stores_are_isolated(self):
        files = ['chat_logs.json', 'feedback.json', 'visitor_reviews.json', 'work_feedback.json',
                 volunteer_service.SESSIONS, volunteer_service.MESSAGES, review_moderation.LOG_FILE]
        for filename in files:
            store._save_json(filename, [dict(id='temple', marker=filename)])
        original = {name: (self.root / name).read_bytes() for name in files}
        sites.activate_site(self.users['developer'], sites.CAMPUS_ID)
        for filename in files:
            self.assertEqual(store._load_json(filename), [])
            store._save_json(filename, [dict(id='campus', marker=filename)])
            self.assertEqual((self.root / filename).read_bytes(), original[filename])
        self.assertEqual(work_feedback._load()[0]['id'], 'campus')
        self.assertEqual(volunteer_service.load(volunteer_service.SESSIONS)[0]['id'], 'campus')
        self.assertEqual(admin_records._records('chat')[0]['id'], 'campus')
        self.assertEqual(review_moderation._load_reviews()[0]['id'], 'campus')
        sites.activate_site(self.users['developer'], sites.LEGACY_ID)
        self.assertEqual(store._load_json('chat_logs.json')[0]['id'], 'temple')

    def test_images_descriptions_profiles_and_routes_stay_with_their_area(self):
        temple_spot = scenic_map_data.attraction_names()[0]
        scenic_admin.save_spot(self.users['admin'], temple_spot, '万佛寺单独保存的介绍内容。')
        user_profile.record_question('visitor', '寺院的历史文化有哪些？')
        temple_content = scenic_admin.CONTENT_FILE.read_bytes()
        sites.activate_site(self.users['developer'], sites.CAMPUS_ID)
        self.assertEqual(scenic_admin.read_content(), {})
        self.assertFalse(user_profile.has_profile(user_profile.get_profile('visitor')))
        self.assertEqual(user_profile.get_profile('visitor')['question_count'], 0)
        scenic_admin.save_spot(self.users['admin'], '又玄图书馆', '这是只属于校区的更新介绍内容。')
        self.assertIn('只属于校区', scenic_facts.get_scenic_facts_prompt())
        self.assertEqual(scenic_admin.CONTENT_FILE.read_bytes(), temple_content)
        defaults = route_store._defaults()
        self.assertEqual(defaults, [])
        fields = dict(name='校园初识路线', hours=1, target='校园访客', headline='校园初识', intro='了解已录入的校园景观资料。',
                      advice='遵守学校现行参观规定。', aliases=[], preference_title='校园初识', preference_subtitle='人文与阅读',
                      stops=[dict(spot='又玄图书馆', tip='了解图书馆。'), dict(spot='钟楼', tip='了解校园景观。')])
        saved = route_store.save_route(self.users['admin'], '', fields)
        self.assertIn(saved['id'], [r['id'] for r in route_store.list_routes()])
        self.assertIn('经纬度', visit_planner.plan(saved['id'], '又玄图书馆'))
        self.assertIn('尚未录入', visit_planner.location_status(dict(latitude=26, longitude=119)))
        sites.activate_site(self.users['developer'], sites.LEGACY_ID)
        self.assertNotIn(saved['id'], [r['id'] for r in route_store.list_routes()])

    def test_request_scope_keeps_inflight_write_in_original_area(self):
        with sites.site_scope(sites.LEGACY_ID):
            sites.activate_site(self.users['developer'], sites.CAMPUS_ID)
            self.assertEqual(sites.active_id(), sites.LEGACY_ID)
            self.assertEqual(sites.current_service_id(), sites.CAMPUS_ID)
            store._save_json('chat_logs.json', [dict(id='inflight-temple')])
        self.assertEqual(sites.active_id(), sites.CAMPUS_ID)
        self.assertEqual(store._load_json('chat_logs.json'), [])
        self.assertEqual(json.loads((self.root / 'chat_logs.json').read_text())[0]['id'], 'inflight-temple')

    def test_old_browser_session_cannot_write_into_new_area(self):
        old = dict(self.users['admin'], service_scenic_id=sites.LEGACY_ID)
        sites.activate_site(self.users['developer'], sites.CAMPUS_ID)
        with self.assertRaises(PermissionError):
            auth.current_account(old)
        with self.assertRaises(PermissionError):
            scenic_admin.save_spot(old, '又玄图书馆', '不应从旧页面写入新景区。')
        self.assertEqual(scenic_admin.read_content(), {})
        with sites.site_scope(sites.LEGACY_ID):
            self.assertEqual(auth.current_account(old)['username'], old['username'])

    def test_coordinates_validate_and_empty_sites_are_usable(self):
        campus = sites.get_site(sites.CAMPUS_ID)
        self.assertTrue(all(s['geo'] is None for s in campus['spots']))
        for value in ([999, 119], ['nan', 119], ['', 119]):
            with self.assertRaises(ValueError):
                sites.validate_spots([dict(name='图书馆', desc='', geo=value)])
        new = sites.save_site(self.users['developer'], '', dict(name='空白景区'))
        sites.activate_site(self.users['developer'], new['id'])
        self.assertEqual(scenic_map_data.load_attractions(), [])
        self.assertIn('暂无游览路线', visit_planner.overview())
        self.assertEqual(scenic_admin.heat_report('', '')[1], [])

    def test_corrupt_registry_never_gets_overwritten(self):
        sites.FILE.write_text('broken json', encoding='utf-8')
        with self.assertRaises(RuntimeError):
            sites.activate_site(self.users['developer'], sites.CAMPUS_ID)
        self.assertEqual(sites.FILE.read_text(encoding='utf-8'), 'broken json')


if __name__ == '__main__':
    unittest.main(verbosity=2)
