"""专区浏览器验证临时服务；所有账号、定位和消息仅进入临时库。"""
import sys
import time
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tools.test_visitor_requirements import RequirementsTest
from src.utils import user_auth as auth, volunteer_service as service

RequirementsTest.setUpClass()
users={}
for i,role in enumerate(('volunteer','volunteer','staff')):
    name=('ui_volunteer','ui_volunteer_two','ui_dispatch')[i]
    auth.register(name,'test1234',role,str(13800915000+i),name+'@example.com')
    users[i]=auth.login(name,'test1234')[2]
service.check_in(users[0],dict(latitude=25.99302,longitude=119.20857,accuracy=12,timestamp=time.time()*1000,account_id=users[0]['id']))
service.send_message(users[2],users[0]['id'],'【临时验证】请到天王殿协助游客引导，收到后回复。')
RequirementsTest.demo.queue().launch(server_name='127.0.0.1',server_port=7863,allowed_paths=[str(ROOT/'assets')])
