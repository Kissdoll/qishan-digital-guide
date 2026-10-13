"""真实页面的临时验证服务，账号和记录均保存在临时目录，不触碰产品数据。"""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.test_visitor_requirements import RequirementsTest
from src.utils import user_auth as auth, data_store as store
from src.utils.scenic_map_data import load_all_spots
from tools.setup_user_features import demo_reviews

RequirementsTest.setUpClass()
for index, role in enumerate(('user', 'staff', 'admin', 'developer')):
    name = 'ui_' + ('visitor' if role == 'user' else role)
    auth.register(name, 'test1234', role=role, phone=str(13800910000 + index), email=name + '@example.com')
store._save_json('visitor_reviews.json', demo_reviews(load_all_spots()))
store.save_feedback('', 2, '内部建议验证：数字人的使用体验需要改进，这条内容不能公开给游客。', username='ui_visitor', public=False)
for name in ('ui_visitor', 'ui_staff', 'ui_admin', 'ui_developer'):
    user = auth.login(name, 'test1234')[2]
    for index in range(12):
        lid = store.log_chat(f'个人讲解验证 {index + 1}：介绍天王殿', f'第 {index + 1} 条完整讲解。天王殿是游览中的景点，本条仅归属 {name}。',
                             username=name, user_id=user['id'], scenic_name='旗山万佛寺', spot='天王殿')
    store.save_feedback(lid, 4, '我的讲解建议：希望介绍更生动。', username=name,
                        user_id=user['id'], scenic_name='旗山万佛寺')
    store.save_feedback('', 5, '我的景区评价：游览体验不错。', username=name, public=True,
                        user_id=user['id'], scenic_name='旗山万佛寺')
from src.utils import work_feedback as work
sender = auth.login('ui_staff', 'test1234')[2]
developer = auth.login('ui_developer', 'test1234')[2]
tid = work.create_ticket(sender, '个人中心建议', '功能建议', '希望个人记录入口更方便。')
work.send_message(developer, tid, '已接收，我会检查。')
RequirementsTest.demo.queue().launch(server_name='127.0.0.1', server_port=7863,
                                    allowed_paths=[str(ROOT / 'assets')])
