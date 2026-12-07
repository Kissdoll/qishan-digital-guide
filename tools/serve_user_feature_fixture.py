"""真实页面的临时验证服务，账号和记录均保存在临时目录，不触碰产品数据。"""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.test_visitor_requirements import RequirementsTest
from src.utils import user_auth as auth, data_store as store
from src.utils.scenic_map_data import load_all_spots
from tools.setup_user_features import demo_reviews

# 可选真实模型验证：记录仍只进入临时库，语音用短静音文件避免无关服务耗时。
import app_sadtalker as app
live_llm_class = app.LLMTalker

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
from tools.seed_work_feedback import seed
seed(store.DATA_DIR)
from tools.seed_admin_conversations import seed as seed_chats
seed_chats(store.DATA_DIR, 200)
if '--live-llm' in sys.argv or '--mock-chat' in sys.argv:
    from types import SimpleNamespace
    import wave
    if '--live-llm' in sys.argv:
        llm = live_llm_class()
        app.LLM_INSTANCE = SimpleNamespace(
            test=lambda **kwargs: llm.test(messages=kwargs['messages'], model=llm.default_model,
                                         max_tokens=kwargs.get('max_tokens', 700)))
    else:
        import json
        from src.utils.followup_questions import split_reply
        def fixture_answer(**kwargs):
            question = kwargs['messages'][-1]['content']
            answer = ('五观堂与万缘斋可了解寺院素斋文化，用斋时注意安静与节约。'
                      if '素斋' in question else '山门为仿宋建筑，可留意飞檐、斗拱和榫卯结构。')
            _, payload = split_reply(answer, question, kwargs['messages'])
            return answer + '<recommended_questions>' + json.dumps(payload, ensure_ascii=False) + '</recommended_questions>'
        app.LLM_INSTANCE = SimpleNamespace(test=fixture_answer)
    silence = str(Path(store.DATA_DIR) / 'voice.wav')
    with wave.open(silence, 'wb') as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(16000)
        audio.writeframes(b'\0\0' * 8000)
    app.TTS_INSTANCE = SimpleNamespace(test=lambda *args, **kwargs: silence)
RequirementsTest.demo.queue().launch(server_name='127.0.0.1', server_port=7863,
                                    allowed_paths=[str(ROOT / 'assets')])
