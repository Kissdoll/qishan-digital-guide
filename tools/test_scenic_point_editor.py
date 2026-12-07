"""Map viewport regression checks; never infer or persist unsaved spot locations."""
import copy
import html
import json
import re
import subprocess
import unittest
from pathlib import Path

from tools import test_scenic_sites as fixtures
from src.utils import scenic_sites as sites
from src.utils.scenic_point_editor import editor_html, initial_view


class PointEditorTests(unittest.TestCase):
    setUp = fixtures.ScenicSitesTests.setUp

    def script(self, site, index=0):
        frame = editor_html(site, site['spots'][index]['id'])
        document = html.unescape(re.search(r'srcdoc="([^"]*)"', frame).group(1))
        return re.search(r'<script>(.*?)</script>', document, re.S).group(1)

    def test_campus_view_is_not_a_saved_spot_coordinate(self):
        site = sites.editable_site(sites.CAMPUS_ID)
        original = copy.deepcopy(site)
        script = self.script(site)
        self.assertEqual(initial_view(site)['center'], [26.03, 119.21])
        self.assertIn('initial_view', script)
        self.assertEqual(site, original)
        self.assertTrue(all(spot['geo'] is None for spot in site['spots']))
        self.assertFalse(sites.FILE.exists())

    def test_campus_location_is_not_reused_for_an_edited_or_different_site(self):
        site = sites.editable_site(sites.CAMPUS_ID)
        for changed in (dict(id='other'), dict(name='其他学校'), dict(address='北京市测试地址')):
            self.assertIsNone(initial_view(dict(site, **changed)))

    def test_actual_iframe_script_focuses_saved_spots_and_works_without_geocoding(self):
        campus = sites.editable_site(sites.CAMPUS_ID)
        saved = copy.deepcopy(campus)
        saved['spots'][0]['geo'] = [26.031, 119.205]
        selected = copy.deepcopy(saved)
        selected['spots'][1]['geo'] = [26.032, 119.206]
        cases = [
            dict(name='unmarked campus works offline', script=self.script(campus), center=[26.03, 119.21], zoom=15),
            dict(name='saved point overrides nationwide cache', script=self.script(saved), center=[26.031, 119.205], zoom=17,
                 remembered=dict(mode='geo', center=[35, 105], zoom=4, positioned=True)),
            dict(name='selected point wins over first point', script=self.script(selected, 1), center=[26.032, 119.206], zoom=17),
            dict(name='unmarked point uses another point in its site', script=self.script(saved, 1), center=[26.031, 119.205], zoom=17),
        ]
        result = subprocess.run(['node', str(Path(__file__).with_suffix('.cjs'))],
                                input=json.dumps(cases), text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('PASS', result.stdout)


if __name__ == '__main__':
    unittest.main()
