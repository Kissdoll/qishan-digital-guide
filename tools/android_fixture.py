"""Temporary four-role backend used by Android tests and the device fixture server."""
import copy
import shutil
import tempfile
import subprocess
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi import FastAPI
from src.utils import user_auth as auth, data_store as store, scenic_sites as sites
from src.utils import scenic_admin, route_store, avatar_manager, avatar_voices, user_profile
from src.utils.miniprogram_api import MiniService, api_router
from src.utils.android_api import mobile_router


class AndroidFixture:
    def __enter__(self):
        self.stack = ExitStack()
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory(prefix='android-guide-test-')))
        original_assets = sites.ROOT / 'assets'
        original_avatars = Path(avatar_manager.AVATAR_DIR)
        for module, name, value in (
            (auth, 'AUTH_FILE', str(self.root / 'data/users.json')),
            (store, 'DATA_DIR', str(self.root / 'data')),
            (sites, 'FILE', self.root / 'data/scenic_sites.json'),
            (scenic_admin, 'CONTENT_FILE', self.root / 'data/scenic_content.json'),
            (scenic_admin, 'HEAT_FILE', self.root / 'data/spot_visits.json'),
            (scenic_admin, 'ROOT', self.root),
            (route_store, 'FILE', self.root / 'data/tour_routes.json'),
            (avatar_manager, 'AVATAR_DIR', str(self.root / 'avatars')),
            (avatar_voices, 'FILE', self.root / 'data/avatar_voices.json'),
            (user_profile, 'DATA_DIR', str(self.root / 'data')),
        ):
            self.stack.enter_context(patch.object(module, name, value))
        state = sites._read()
        effective = sites.editable_site()
        effective['content_managed'] = True
        effective.setdefault('version', 0)
        state['sites'] = [effective if site['id'] == effective['id'] else site for site in state['sites']]
        sites._write(state)
        paths = {effective.get('cover'), effective.get('guide_image')}
        for spot in effective['spots']:
            paths.update(spot.get('images') or [])
        for relative in paths:
            if relative and (original_assets / relative).is_file():
                destination = self.root / 'assets' / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(original_assets / relative, destination)
        self.stack.enter_context(patch.object(sites, 'ROOT', self.root))
        shutil.copytree(original_avatars, self.root / 'avatars', dirs_exist_ok=True)
        from tools.test_miniprogram_voice import Engine
        self.engine = Mock(default_model='test-qwen')
        self.engine.test.return_value = '根据已录入资料给出的景区介绍。'
        self.engine.test_vl.return_value = ('这是已录入景点的介绍。', 'test-vl')
        self.service = MiniService(lambda: self.engine, voice_engine_factory=Engine)
        self.app = FastAPI()
        self.app.include_router(api_router(self.service))
        self.app.include_router(mobile_router(self.service, video_renderer=self.video))
        for index, (name, role) in enumerate((('visitor', 'user'), ('other', 'user'), ('volunteer_test', 'volunteer'),
                                             ('staff_test', 'staff'), ('admin_test', 'admin'), ('developer_test', 'developer'))):
            ok, message = auth.register(name, 'test1234', role=role, phone=str(13800870000 + index), email=name + '@example.com')
            if not ok:
                raise RuntimeError(message)
        return self

    @staticmethod
    def video(user, text, folder):
        executable = Path(__file__).resolve().parents[1] / 'ffmpeg.exe'
        output = folder / 'guide.mp4'
        subprocess.run([str(executable), '-hide_banner', '-loglevel', 'error', '-y',
                        '-f', 'lavfi', '-i', 'color=c=0x7055cf:s=128x128:d=2',
                        '-f', 'lavfi', '-i', 'anullsrc=r=16000:cl=mono', '-shortest',
                        '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', str(output)],
                       check=True, timeout=20, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        return output

    def __exit__(self, *args):
        self.stack.__exit__(*args)
