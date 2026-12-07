"""End-to-end material ownership, inactive editing and migration regressions."""
import copy
import unittest
from unittest.mock import patch

from tools import test_scenic_sites as site_tests
from tools import test_visitor_requirements as requirement_tests
from src.utils import scenic_sites as sites, scenic_admin, scenic_map_data, scenic_facts
from src.utils import route_store, recommendation, user_auth as auth
from src.utils.scenic_sites_ui import FIELDS, PRESENTATION


class CenterDataTests(unittest.TestCase):
    setUp = site_tests.ScenicSitesTests.setUp

    def publish_material(self, site_id):
        site = sites.editable_site(site_id)
        return sites.save_site(self.users['developer'], site_id,
                               dict(site, content_managed=True), site['version'])

    def test_complete_legacy_material_is_editable_and_no_stale_override_resurrects(self):
        scenic_admin.save_spot(self.users['admin'], '山门', '这是原后台曾经保存的山门介绍内容。')
        original = sites.editable_site(sites.LEGACY_ID)
        self.assertGreaterEqual(len(original['spots']), 16)
        self.assertIn('这是原后台', next(s for s in original['spots'] if s['name'] == '山门')['desc'])
        self.assertIn('文物', original['knowledge'])
        self.assertTrue(original['opening'])
        original.update(content_managed=True, opening='仅测试周三开放', tickets='测试票务说明', knowledge='新的补充讲解资料')
        original['spots'][0].update(desc='新的景点图册介绍内容', facts='这是新的数字人讲解知识')
        saved = sites.save_site(self.users['developer'], sites.LEGACY_ID, original, original['version'])
        self.assertEqual(scenic_map_data.load_all_spots()[0]['desc'], '新的景点图册介绍内容')
        prompt = scenic_facts.get_scenic_facts_prompt()
        self.assertIn('仅测试周三开放', prompt)
        self.assertIn('这是新的数字人讲解知识', prompt)
        self.assertNotIn('07:00', prompt)
        self.assertNotIn('这是原后台', prompt)
        scenic_admin.save_spot(self.users['admin'], '山门', '管理后台再次修改，管理中心必须读到同一份介绍。')
        latest = sites.editable_site()
        self.assertGreater(latest['version'], saved['version'])
        self.assertIn('管理后台再次修改', next(s for s in latest['spots'] if s['name'] == '山门')['desc'])
        with self.assertRaises(ValueError):
            sites.save_site(self.users['developer'], sites.LEGACY_ID, saved, saved['version'])

    def test_inactive_material_and_route_are_isolated_from_published_area(self):
        token = sites.active_token()
        campus = self.publish_material(sites.CAMPUS_ID)
        session = dict(self.users['developer'], service_scenic_id=sites.LEGACY_ID)
        with sites.edit_scope(session, sites.CAMPUS_ID) as account:
            route = route_store.save_route(account, '', dict(
                name='校区文化游', hours=1.5, target='校园游客', headline='从图书馆到湖畔',
                intro='先了解又玄图书馆，再沿途参观星雨湖。', advice='遵守学校实际通行规定。', aliases=[],
                preference_title='校园文化', preference_subtitle='了解校园景观',
                stops=[dict(spot='又玄图书馆', tip='了解图书馆历史'), dict(spot='星雨湖', tip='欣赏湖畔环境')] ))
        self.assertEqual(sites.active_token(), token)
        self.assertNotIn(route['id'], [r['id'] for r in route_store.list_routes()])
        sites.activate_site(self.users['developer'], sites.CAMPUS_ID)
        self.assertIn(route['id'], [r['id'] for r in route_store.list_routes()])
        self.assertNotEqual(sites.active_token(), token)
        with self.assertRaises(ValueError):
            sites.save_site(self.users['developer'], sites.CAMPUS_ID,
                            dict(campus, spots=[s for s in campus['spots'] if s['name'] != '星雨湖']), campus['version'])
        for role in ('admin', 'staff', 'volunteer', 'user'):
            with self.assertRaises(PermissionError):
                with sites.edit_scope(dict(self.users[role], role='developer'), sites.LEGACY_ID):
                    self.fail('forged developer accessed inactive profile')

    def test_legacy_default_route_references_prevent_accidental_spot_deletion(self):
        site = sites.editable_site(sites.LEGACY_ID)
        with self.assertRaises(ValueError):
            sites.save_site(self.users['developer'], sites.LEGACY_ID,
                            dict(site, content_managed=True, spots=[]), site['version'])
        self.assertFalse(sites.FILE.exists())

    def test_managed_image_and_new_spot_changes_share_the_same_source(self):
        self.publish_material(sites.LEGACY_ID)
        scenic_admin.add_spot(self.users['admin'], '游客休息区', '这是一个新录入的游客休息区域，具体服务开放时间应以现场公告为准。')
        self.assertIn('游客休息区', scenic_map_data.attraction_names())
        self.assertIn('游客休息区', recommendation.current_attraction_keywords())
        scenic_admin.delete_added_spot(self.users['admin'], '游客休息区')
        self.assertNotIn('游客休息区', scenic_map_data.attraction_names())
        images = scenic_admin.spot_images('山门')
        self.assertTrue(images)
        scenic_admin.delete_spot_image(self.users['admin'], '山门', 0)
        self.assertEqual(len(scenic_admin.spot_images('山门')), len(images) - 1)

    def test_renaming_unreferenced_spot_keeps_its_images_and_identifier(self):
        site = sites.editable_site(sites.CAMPUS_ID)
        site['spots'][0]['name'] = '又玄图书馆新名称'
        site.update(content_managed=True)
        previous = sites.editable_site(sites.CAMPUS_ID)['spots'][0]
        saved = sites.save_site(self.users['developer'], site['id'], site, site['version'])
        self.assertEqual(saved['spots'][0]['id'], previous['id'])
        self.assertEqual(saved['spots'][0]['images'], previous['images'])

    def test_manual_geo_marking_is_scoped_and_published_to_frontend(self):
        from src.utils.scenic_point_editor import save_point, editor_html
        campus = sites.editable_site(sites.CAMPUS_ID)
        spot = campus['spots'][0]
        draft = dict(site_id=campus['id'], spot_id=spot['id'], version=campus['version'], kind='geo', value=[26.0, 119.2])
        before = sites.active_token()
        saved = save_point(self.users['developer'], campus['id'], campus['version'], spot['id'], draft)
        self.assertEqual(sites.active_token(), before)
        self.assertEqual(saved['spots'][0]['geo'], [26.0, 119.2])
        self.assertIn('真实地图标点', editor_html(saved, spot['id']))
        sites.activate_site(self.users['developer'], campus['id'])
        self.assertEqual(scenic_map_data.load_attractions()[0]['geo'], [26.0, 119.2])
        for role in ('admin', 'staff', 'volunteer', 'user'):
            with self.assertRaises(PermissionError):
                save_point(dict(self.users[role], role='developer'), campus['id'], saved['version'], spot['id'], draft)

    def test_guide_marking_rejects_stale_cross_site_and_out_of_image_positions(self):
        from src.utils.scenic_point_editor import save_point
        site = sites.editable_site(sites.LEGACY_ID)
        spot = site['spots'][0]
        draft = dict(site_id=site['id'], spot_id=spot['id'], version=site['version'], kind='px', value=[100, 200])
        saved = save_point(self.users['developer'], site['id'], site['version'], spot['id'], draft)
        self.assertEqual(saved['spots'][0]['px'], [100, 200])
        content = sites.FILE.read_bytes()
        for bad in (dict(draft, site_id=sites.CAMPUS_ID, version=saved['version']),
                    dict(draft, value=[99999, 99999], version=saved['version']),
                    dict(draft, value=[float('nan'), 1], version=saved['version']), draft):
            with self.assertRaises(ValueError):
                save_point(self.users['developer'], site['id'], saved['version'], spot['id'], bad)
            self.assertEqual(sites.FILE.read_bytes(), content)
        cleared = save_point(self.users['developer'], site['id'], saved['version'], spot['id'],
                             dict(draft, version=saved['version'], value=None))
        self.assertIsNone(cleared['spots'][0]['px'])
        self.assertEqual(cleared['spots'][0]['geo'], saved['spots'][0]['geo'])


class CenterUITests(requirement_tests.RequirementsTest):
    # Run only the additional scenarios; reuse the isolated app fixture.
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        auth.register('full_center_developer', 'test1234', role='developer',
                      phone='13800824444', email='full-center@example.com')
        cls.developer = auth.login('full_center_developer', 'test1234')[2]

    def save_form(self, site):
        return self.event('save_site').fn(self.developer, site['id'], site['version'],
            *(site.get(key, '') for key in FIELDS),
            str(sites.ROOT / 'assets' / site['cover']) if site.get('cover') else None,
            str(sites.ROOT / 'assets' / site['guide_image']) if site.get('guide_image') else None,
            site.get('rules', ''), *(site.get(key, '') for key in PRESENTATION))

    def test_center_full_profile_save_drives_public_surfaces_and_images(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as directory, patch.object(sites, 'FILE', Path(directory) / 'sites.json'):
            campus = sites.editable_site(sites.CAMPUS_ID)
            campus.update(login_title='资料中心配置的登录标题', footer_text='资料中心配置的页脚',
                          welcome_title='资料中心欢迎标题', opening='测试预约信息', rules='测试参观须知')
            saved = self.save_form(campus)
            self.assertEqual(len(saved), len(self.event('save_site').outputs))
            self.assertIn('景区信息、封面和页面文案已保存', str(saved))
            profile = sites.get_site(sites.CAMPUS_ID)
            self.assertTrue(profile['content_managed'])
            spot_event = self.event('load_center_spot')
            spot_values = spot_event.fn(self.developer, profile['id'], '又玄图书馆')
            self.assertTrue(next(v for c, v in zip(spot_event.outputs, spot_values) if c.elem_id == 'scenic-site-photos')['value'])
            removed = self.event('remove_center_photo').fn(self.developer, profile['id'], profile['version'], '又玄图书馆', None, 0)
            self.assertIn('景点图片已保存', str(removed))
            self.assertEqual(sites.get_site(profile['id'])['spots'][0]['images'], [])
            sites.activate_site(self.developer, sites.CAMPUS_ID)
            load = self.event('_load_service_surfaces')
            values = load.fn()
            output = {c.elem_id: v for c, v in zip(load.outputs, values) if c.elem_id}
            self.assertIn('资料中心配置的登录标题', output['lg-hero'])
            self.assertNotIn('资料中心配置的页脚', str(values))
            self.assertIn('测试预约信息', output['scenic-map-frame'])
            self.assertIn('资料中心欢迎标题', output['scenic-service-watch'])

    def test_center_route_callbacks_edit_inactive_profile_and_revalidate_developer(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as directory, patch.object(sites, 'FILE', Path(directory) / 'sites.json'), \
                patch.object(route_store, 'FILE', Path(directory) / 'tour_routes.json'):
            original = route_store.list_routes()[0]
            fields = dict(original, name='中心维护校区路线')
            rows = [['又玄图书馆', '了解图书馆'], ['钟楼', '了解钟楼']]
            call = self.event('center_save_route')
            args = [self.developer, '', None, fields['name'], fields['hours'], fields['target'], fields['headline'],
                    fields['intro'], fields['advice'], '', fields['preference_title'], fields['preference_subtitle'], rows, sites.CAMPUS_ID]
            out = call.fn(*args)
            self.assertEqual(len(out), len(call.outputs))
            self.assertIn('已保存', str(out))
            self.assertEqual(sites.active_id(), sites.LEGACY_ID)
            with sites.site_scope(sites.CAMPUS_ID):
                self.assertEqual(route_store.list_routes()[0]['name'], fields['name'])
            args[0] = auth.login('admin', 'admin123')[2]
            denied = call.fn(*args)
            self.assertNotIn('已保存', str(denied))

    def test_source_section_and_spot_table_removed_while_editor_remains(self):
        labels = [c['props'].get('label') for c in self.demo.config['components'] if c['type'] == 'tabitem']
        self.assertNotIn('资料来源', labels)
        ids = {c['props'].get('elem_id') for c in self.demo.config['components']}
        self.assertNotIn('scenic-site-points', ids)
        self.assertIn('scenic-site-photo-spot', ids)
        self.assertIn('scenic-site-spot-save', ids)
        gallery = next(c for c in self.demo.config['components'] if c['props'].get('elem_id') == 'scenic-site-photos')
        self.assertEqual(gallery['props']['object_fit'], 'contain')
        self.assertTrue(gallery['props']['preview'])

    def test_spot_form_rename_keeps_hidden_identity_coordinates_and_images(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as directory, patch.object(sites, 'FILE', Path(directory) / 'sites.json'):
            site = sites.editable_site(sites.CAMPUS_ID)
            original = site['spots'][0]
            result = self.event('save_center_spot').fn(self.developer, site['id'], site['version'], original['id'],
                '校区图书馆新名字', original['desc'], '图书馆；校园图书馆', original['facts'])
            self.assertIn('景点资料已保存', str(result))
            current = sites.editable_site(site['id'])['spots'][0]
            self.assertEqual(current['id'], original['id'])
            self.assertEqual(current['images'], original['images'])
            self.assertEqual(current['geo'], original['geo'])

    def test_marker_save_and_clear_refresh_public_map_without_touching_login_or_editor(self):
        import json
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as directory, patch.object(sites, 'FILE', Path(directory) / 'sites.json'):
            account = dict(self.developer, service_scenic_id=sites.active_id())
            load = self.event('_load_service_surfaces')
            refresh = self.event('_refresh_service_surfaces')
            previous = next(v for c, v in zip(load.outputs, load.fn()) if c.elem_id == 'scenic-service-watch')
            site = sites.editable_site()
            spot = site['spots'][0]
            arguments = [previous, '山门', '山门', '山门', route_store.list_routes()[0]['id'], '']
            # Idle polls must not rebuild the map or reset any selected option.
            self.assertTrue(all(v == {'__type__': 'update'} for v in refresh.fn(*arguments)))
            draft = dict(site_id=site['id'], spot_id=spot['id'], version=site['version'], kind='geo', value=[26.03, 119.21])
            saved = self.event('save_center_point').fn(account, site['id'], site['version'], spot['id'], draft)
            self.assertIn('标点已保存', str(saved))
            updated = refresh.fn(*arguments)
            self.assertEqual(len(updated), len(refresh.outputs))
            values = {c.elem_id: v for c, v in zip(refresh.outputs, updated) if c.elem_id}
            self.assertIn('119.21', values['scenic-map-frame'])
            self.assertEqual(json.loads(values['scenic-service-watch'])['id'], site['id'])
            self.assertNotEqual(json.loads(previous)['token'], json.loads(values['scenic-service-watch'])['token'])
            # Login state, tabs and the editor/form cannot be changed by polling.
            self.assertFalse(any((c.elem_id or '').startswith('scenic-site-') for c in refresh.outputs))
            self.assertFalse(any(c.__class__.__name__ in ('Tabs', 'Tab') for c in refresh.outputs))
            # Route-card pagination legitimately refreshes its own State. The
            # account State must remain untouched, as must every other State.
            route_page = self.event('_sync_visit_surfaces').inputs[-1]
            self.assertTrue(all(c is route_page for c in refresh.outputs if c.__class__.__name__ == 'State'))
            self.assertNotIn(self.event('open_center_marker').inputs[0], refresh.outputs)
            self.assertEqual(auth.current_account(account)['username'], account['username'])
            for component, result in zip(refresh.outputs, updated):
                if component is refresh.inputs[1]:
                    self.assertEqual(result['value'], '山门')
                if component is next(c for c in load.outputs if c.elem_id == 'visit-route-options'):
                    self.assertEqual(result['value'], arguments[4])
            latest = sites.editable_site()
            cleared = self.event('clear_center_geo').fn(account, site['id'], latest['version'], spot['id'])
            self.assertIn('标点已保存', str(cleared))
            arguments[0] = values['scenic-service-watch']
            after_clear = refresh.fn(*arguments)
            self.assertNotEqual(after_clear, updated)
            self.assertIsNone(sites.editable_site()['spots'][0]['geo'])
            self.assertEqual(auth.current_account(account)['username'], account['username'])

    def test_inactive_edits_do_not_rebuild_public_surfaces(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as directory, patch.object(sites, 'FILE', Path(directory) / 'sites.json'):
            load = self.event('_load_service_surfaces')
            previous = next(v for c, v in zip(load.outputs, load.fn()) if c.elem_id == 'scenic-service-watch')
            campus = sites.editable_site(sites.CAMPUS_ID)
            campus['intro'] = '保存未启用的景区资料'
            self.save_form(campus)
            self.assertTrue(all(v == {'__type__': 'update'} for v in
                                self.event('_refresh_service_surfaces').fn(previous, '', '', '', '', '')))

    def test_cover_upload_saves_only_cover_and_preserves_editor_fields(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as directory, patch.object(sites, 'FILE', Path(directory) / 'sites.json'):
            site = sites.editable_site(sites.CAMPUS_ID)
            picture = site['spots'][0]['images'][0]
            event = self.event('save_center_cover')
            token = sites.active_token()
            with patch('src.utils.scenic_sites_ui._upload', return_value=(picture, None)):
                results = event.fn(self.developer, site['id'], site['version'], 'upload.jpg', site['spots'][0]['id'])
            self.assertEqual(sites.get_site(site['id'])['cover'], picture)
            self.assertEqual(sites.active_token(), token, 'inactive cover must not replace the serving area')
            self.assertEqual(len(results), len(event.outputs))
            for component, result in zip(event.outputs, results):
                if component.elem_id == 'scenic-site-marker':
                    self.assertIn('version&quot;: ' + str(site['version'] + 1), result)
                elif component.elem_id not in ('scenic-site-cover', 'scenic-site-message') and component.__class__.__name__ != 'State':
                    self.assertEqual(result, {'__type__': 'update'})
            latest = sites.get_site(site['id'])
            stale = event.fn(self.developer, site['id'], site['version'], 'upload.jpg')
            self.assertIn('资料已更新', str(stale))
            self.assertEqual(sites.get_site(site['id']), latest)
            admin = auth.login('admin', 'admin123')[2]
            denied = event.fn(admin, site['id'], latest['version'], 'upload.jpg')
            self.assertNotIn('自动保存', str(denied))
            self.assertEqual(sites.get_site(site['id']), latest)

    def test_marker_modal_requires_developer_and_saved_spot(self):
        site = sites.editable_site()
        event = self.event('open_center_marker')
        self.assertTrue(event.fn(self.developer, site['id'], site['spots'][0]['id'])[0]['visible'])
        self.assertFalse(event.fn(self.developer, site['id'], '__new__')[0]['visible'])
        self.assertFalse(event.fn(auth.login('admin', 'admin123')[2], site['id'], site['spots'][0]['id'])[0]['visible'])
        components = {c['props'].get('elem_id'): c for c in self.demo.config['components']}
        self.assertEqual(components['scenic-site-marker-entry']['type'], 'button')
        self.assertFalse(components['scenic-site-marker-dialog']['props']['visible'])
        self.assertFalse(components['scenic-site-photo-section']['props']['open'])
        self.assertNotIn('scenic-site-spot-new', components)

    def test_service_poll_tolerates_initial_empty_or_non_object_payload(self):
        refresh = self.event('_refresh_service_surfaces')
        for payload in ('', 'null', '[]', 'invalid', None):
            self.assertEqual(len(refresh.fn(payload, '', '', '', '', '')), len(refresh.outputs))

    def test_service_updates_follow_actions_instead_of_a_timer(self):
        components = {c['id']: c for c in self.demo.config['components']}
        refresh_events = [d for d in self.demo.config['dependencies']
                          if d['id'] in [key for key, event in self.demo.fns.items()
                                         if event.fn is not None and event.fn.__name__ == '_refresh_service_surfaces']]
        self.assertTrue(refresh_events)
        for event in refresh_events:
            self.assertIsNotNone(event['trigger_after'])
            self.assertTrue(all(target[0] is None or components[target[0]]['type'] != 'timer' for target in event['targets']))
        timers = [c for c in components.values() if c['type'] == 'timer']
        self.assertFalse(any(c['props'].get('value') == 2 for c in timers))
        self.assertTrue(all(not c['props'].get('active') for c in timers))
        from types import SimpleNamespace
        activity = self.event('_section_timer_activity').fn
        self.assertEqual([v['active'] for v in activity(SimpleNamespace(value='景区管理中心', selected=True))], [False])
        self.assertEqual([v['active'] for v in activity(SimpleNamespace(value='景区地图', selected=True))], [True])
        self.assertEqual([v['active'] for v in activity(SimpleNamespace(value='志愿者专区', selected=True))], [False])
        self.assertFalse(any(type(c).__name__ == 'Timer' for c in self.event('volunteer_refresh').outputs))

    def test_both_upload_entries_have_fixed_equal_size_and_saved_cover_value(self):
        components = {c['props'].get('elem_id'): c for c in self.demo.config['components']}
        for key in ('scenic-site-cover', 'scenic-site-guide'):
            self.assertEqual(components[key]['props']['height'], 384)
            self.assertTrue(components[key]['props']['interactive'])
            self.assertEqual(components[key]['props']['sources'], ['upload'])
        self.assertEqual([c.elem_id for c in self.event('save_center_cover').outputs],
                         [None, 'scenic-site-cover', 'scenic-site-message', 'scenic-site-marker'])

    def test_reload_reads_latest_saved_profile_without_activating_it(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as directory, patch.object(sites, 'FILE', Path(directory) / 'sites.json'):
            original_active = sites.active_id()
            campus = sites.editable_site(sites.CAMPUS_ID)
            saved = sites.save_site(self.developer, campus['id'], dict(campus, intro='另一窗口保存的最新简介'), campus['version'])
            event = self.event('load_site')
            values = event.fn(self.developer, campus['id'])
            self.assertEqual(len(values), len(event.outputs))
            self.assertEqual(values[1], saved['version'])
            by_id = {c.elem_id: value for c, value in zip(event.outputs, values) if c.elem_id}
            self.assertEqual(by_id['scenic-site-intro'], '另一窗口保存的最新简介')
            self.assertEqual(sites.active_id(), original_active)

    def test_modal_spot_selection_uses_canonical_editor_and_rejects_invalid_choices(self):
        site = sites.editable_site(sites.CAMPUS_ID)
        choose = self.event('choose_center_marker_spot')
        load = self.event('load_center_spot')
        for spot in site['spots']:
            selected = choose.fn(self.developer, site['id'], spot['id'])
            self.assertEqual(selected['value'], spot['id'])
            values = load.fn(self.developer, site['id'], selected['value'])
            self.assertEqual(len(values), len(load.outputs))
            by_id = {c.elem_id: value for c, value in zip(load.outputs, values) if c.elem_id}
            self.assertEqual(by_id['scenic-site-spot-name'], spot['name'])
            self.assertEqual(by_id['scenic-site-marker-spot']['value'], spot['id'])
            self.assertNotIn('__new__', [key for _, key in by_id['scenic-site-marker-spot']['choices']])
            self.assertIn(spot['id'], by_id['scenic-site-marker'])
        self.assertNotIn('value', choose.fn(self.developer, site['id'], '__new__'))
        self.assertNotIn('value', choose.fn(auth.login('admin', 'admin123')[2], site['id'], site['spots'][0]['id']))
        # Programmatic mirroring must never trigger another selection write.
        config = next(d for d in self.demo.config['dependencies'] if d['id'] == next(
            key for key, event in self.demo.fns.items() if event is choose))
        self.assertEqual([target[1] for target in config['targets']], ['input'])

    def test_inflight_modal_selection_cannot_modify_the_previous_spot(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as directory, patch.object(sites, 'FILE', Path(directory) / 'sites.json'):
            site = sites.editable_site(sites.CAMPUS_ID)
            old_key, new_key = [s['id'] for s in site['spots'][:2]]
            draft = dict(site_id=site['id'], spot_id=old_key, version=site['version'], kind='geo', value=[26.03, 119.20])
            save = self.event('save_center_point').fn(self.developer, site['id'], site['version'], old_key, draft, new_key)
            self.assertIn('景点切换中', str(save))
            clear = self.event('clear_center_geo').fn(self.developer, site['id'], site['version'], old_key, new_key)
            self.assertIn('景点切换中', str(clear))
            self.assertEqual(sites.editable_site(site['id']), site)
            self.assertFalse(sites.FILE.exists())


# Avoid rerunning inherited requirement tests in this dedicated integration class.
for _name in dir(requirement_tests.RequirementsTest):
    if _name.startswith('test_'):
        setattr(CenterUITests, _name, None)


if __name__ == '__main__':
    unittest.main()
