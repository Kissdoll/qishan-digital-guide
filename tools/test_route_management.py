"""Isolated route CRUD, permissions and front-end integration checks."""
import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.utils import route_store as routes, recommendation as rec, visit_planner as planner
from src.utils import user_auth as auth, scenic_sites as sites
from src.utils.route_admin_ui import build_route_admin, move_station, parse_stations, route_choices, station_rows


class RouteManagementTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='route-management-')
        self.addCleanup(self.temp.cleanup)
        for module, name, value in ((routes, 'FILE', Path(self.temp.name) / 'routes.json'),
                                     (sites, 'FILE', Path(self.temp.name) / 'sites.json'),
                                     (auth, 'AUTH_FILE', str(Path(self.temp.name) / 'users.json'))):
            patcher = patch.object(module, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.users = {}
        for index, role in enumerate(('admin', 'developer', 'staff', 'user')):
            auth.register('tester_' + role, 'test1234', role=role,
                          phone=str(13800100000 + index), email=role + '@example.com')
            self.users[role] = auth.login('tester_' + role, 'test1234')[2]
        self.original = routes.list_routes()[0]

    def new_fields(self):
        fields = copy.deepcopy(self.original)
        fields.update(name='新建建筑游览路线', intro='这是一条用于验证新增保存的建筑主题路线。',
                      preference_title='建筑漫游', preference_subtitle='欣赏建筑细节', aliases=['建筑漫游路线'])
        fields['stops'] = [dict(spot='山门', tip='先欣赏山门建筑。'),
                           dict(spot='天王殿', tip='再参观天王殿。')]
        return fields

    def test_default_routes_and_themes_are_available_without_writes(self):
        self.assertEqual(len(routes.list_routes()), 4)
        self.assertFalse(routes.FILE.exists())
        for route in routes.list_routes():
            self.assertIn(route['intro'], planner.details(route['id']))
            self.assertIn(route['name'], planner.overview())

    def test_create_query_edit_and_delete_update_every_consumer(self):
        created = routes.save_route(self.users['admin'], '', self.new_fields())
        rid = created['id']
        self.assertIn(rid, [value for _, value in planner.choices()])
        self.assertIn(rid, [value for _, value in route_choices('建筑')])
        self.assertEqual(rec.visit_preference(rid)['title'], '建筑漫游')
        self.assertIn('新建建筑游览路线', rec.build_visit_preference_prompt(rid))
        self.assertEqual(rec.detect_routes('建筑漫游路线怎么走')[0][0]['id'], rid)
        self.assertIn('再参观天王殿', planner.details(rid))
        self.assertIn('下一站：天王殿', planner.plan(rid, '山门'))
        edited = dict(created, name='建筑体验新路线', hours=1.5,
                      intro='新的路线简介已经保存，前台应当马上显示。', aliases=['建筑体验路线'],
                      stops=list(reversed(created['stops'])))
        saved = routes.save_route(self.users['developer'], rid, edited, created['version'])
        self.assertEqual(saved['id'], rid)
        self.assertIn(edited['intro'], planner.overview())
        self.assertIn('下一站：山门', planner.plan(rid, '天王殿'))
        mapped = next(r for r in rec.routes_for_map()['routes'] if r['id'] == rid)
        self.assertEqual(mapped['stops'], ['天王殿', '山门'])
        self.assertEqual(rec.detect_routes('建筑体验路线怎么走')[0][0]['id'], rid)
        names = [r['name'] for r in rec.get_recommendations([('游览路线', 1)], top_n=20)]
        self.assertIn('建筑体验新路线（约 1.5 小时）', names)
        self.assertNotIn('新建建筑游览路线（约 3 小时）', names)
        self.assertEqual(json.loads(routes.FILE.read_text(encoding='utf-8'))['routes'][-1], saved)
        routes.delete_route(self.users['admin'], rid, saved['version'])
        self.assertNotIn(rid, [value for _, value in planner.choices()])
        self.assertIsNone(rec.find_route(rid))
        self.assertIsNone(rec.visit_preference(rid))
        self.assertEqual(rec.build_visit_preference_prompt(rid), '')

    def test_deleting_default_and_all_routes_never_resurrects_defaults(self):
        for route in routes.list_routes():
            routes.delete_route(self.users['admin'], route['id'], route['version'])
        self.assertEqual(routes.list_routes(), [])
        self.assertEqual(planner.choices(), [])
        self.assertEqual(rec.current_preferences(), [])
        self.assertEqual(rec.detect_routes('怎么逛'), [])
        self.assertEqual(rec.get_recommendations([('游览路线', 1)]), [])
        self.assertIn('暂无游览路线', planner.overview())
        self.assertIn('请选择', planner.plan(self.original['id'], '山门'))
        created = routes.save_route(self.users['admin'], '', self.new_fields())
        self.assertEqual([r['id'] for r in routes.list_routes()], [created['id']])

    def test_permissions_are_revalidated_for_create_edit_and_delete(self):
        for role in ('staff', 'user'):
            forged = dict(self.users[role], role='developer')
            with self.assertRaises(PermissionError):
                routes.save_route(forged, '', self.new_fields())
            with self.assertRaises(PermissionError):
                routes.delete_route(forged, self.original['id'], 0)
        auth.ban_user(self.users['admin']['username'])
        with self.assertRaises(PermissionError):
            routes.save_route(self.users['admin'], '', self.new_fields())
        self.assertFalse(routes.FILE.exists())

    def test_bad_inputs_do_not_modify_the_persisted_routes(self):
        good = routes.save_route(self.users['admin'], '', self.new_fields())
        original_bytes = routes.FILE.read_bytes()
        bad_cases = [dict(hours=float('nan')), dict(hours=-1), dict(name=''),
                     dict(intro='<script>bad</script>'), dict(stops=[]),
                     dict(stops=[dict(spot='不存在的景点', tip='不存在'), dict(spot='山门', tip='山门')]),
                     dict(stops=[dict(spot='山门', tip='山门')] * 2)]
        for change in bad_cases:
            with self.subTest(change=change), self.assertRaises(ValueError):
                routes.save_route(self.users['admin'], good['id'], dict(good, **change), good['version'])
            self.assertEqual(routes.FILE.read_bytes(), original_bytes)
        with self.assertRaises(ValueError):
            routes.save_route(self.users['admin'], '', self.new_fields())

    def test_stale_editor_cannot_overwrite_or_delete_newer_content(self):
        saved = routes.save_route(self.users['admin'], self.original['id'], self.original, 0)
        with self.assertRaises(ValueError):
            routes.save_route(self.users['admin'], self.original['id'], self.original, 0)
        with self.assertRaises(ValueError):
            routes.delete_route(self.users['admin'], self.original['id'], 0)
        routes.delete_route(self.users['admin'], saved['id'], saved['version'])
        with self.assertRaises(ValueError):
            routes.save_route(self.users['admin'], saved['id'], saved, saved['version'])

    def test_corrupt_storage_is_not_overwritten(self):
        for raw in ('broken json', '{}', '{"schema":1,"routes":[{}]}'):
            routes.FILE.write_text(raw, encoding='utf-8')
            with self.assertRaises(RuntimeError):
                routes.save_route(self.users['admin'], '', self.new_fields())
            self.assertEqual(routes.FILE.read_text(encoding='utf-8'), raw)

    def test_station_editor_preserves_order_and_details(self):
        rows = station_rows(self.new_fields())
        moved, index = move_station(rows, 1, -1)
        self.assertEqual(index, 0)
        self.assertEqual([s['spot'] for s in parse_stations(moved)], ['天王殿', '山门'])
        self.assertTrue(all(len(row) == 2 for row in rows))
        self.assertEqual(parse_stations([['山门', '先看整体'], ['', '']],
                                        [dict(spot='山门', **{'as': '入口建筑'})]),
                         [dict(spot='山门', **{'as': '入口建筑'}, tip='先看整体')])

    def test_management_ui_callbacks_save_load_refresh_and_delete(self):
        import gradio as gr
        with gr.Blocks(analytics_enabled=False) as demo:
            state = gr.State(self.users['admin'])
            signal = gr.Textbox()
            build_route_admin(state, lambda: '同步完成', [], [signal])
        self.addCleanup(demo.close)
        events = {e.fn.__name__: e for e in demo.fns.values() if e.fn is not None}
        components = demo.config['components']
        self.assertFalse(any(c['props'].get('elem_id') == 'route-admin-query' for c in components))
        self.assertFalse(any(c['type'] == 'button' and c['props'].get('value') == '查询 / 刷新' for c in components))
        self.assertNotIn('search_routes', events)
        self.assertTrue(any(c['props'].get('elem_id') == 'route-admin-create' for c in components))
        load = events['load_route']
        result = load.fn(self.users['admin'], self.original['id'])
        self.assertEqual(len(result), len(load.outputs))
        self.assertEqual(result[0], self.original['id'])
        fields = self.new_fields()
        saved = events['save_route'].fn(self.users['admin'], '', None,
                fields['name'], fields['hours'], fields['target'], fields['headline'], fields['intro'],
                fields['advice'], '\n'.join(fields['aliases']), fields['preference_title'],
                fields['preference_subtitle'], station_rows(fields))
        self.assertEqual(len(saved), len(load.outputs))
        self.assertIn('已保存', saved[-2])
        self.assertEqual(events['refresh_routes'].fn(self.users['admin'], saved[0])[0], saved[0])
        fresh = events['new_route'].fn(self.users['admin'])
        self.assertEqual(fresh[0], '')
        self.assertIsNone(fresh[-1]['value'])
        refused = events['delete_route'].fn(self.users['admin'], saved[0], saved[1], False)
        self.assertIn('请先勾选', refused[-2])
        deleted = events['delete_route'].fn(self.users['admin'], saved[0], saved[1], True)
        self.assertIn('已删除', deleted[-2])
        self.assertIsNone(rec.find_route(saved[0]))


if __name__ == '__main__':
    unittest.main(verbosity=2)
