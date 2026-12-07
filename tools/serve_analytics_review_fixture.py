"""仅临时库的滚动评论及时间维度页面验证服务。"""
from datetime import datetime,timedelta
from tools.test_visitor_requirements import RequirementsTest
from src.utils import user_auth as auth,data_store as store
RequirementsTest.setUpClass()
for i,role in enumerate(('user','developer','staff')):
    name='ui_visitor' if role=='user' else 'ui_'+role
    auth.register(name,'test1234',role=role,phone=str(13800919960+i),email=name+'@example.com')
rows=[]
for spot,prefix,count in [('', 'scenic',60),('山门','spot',35)]:
    for i in range(count):
        rows.append(dict(id=prefix+'-%03d'%i,timestamp=(datetime(2024,6,3)+timedelta(minutes=i)).strftime('%Y-%m-%d %H:%M:%S'),
            username='ui_visitor',rating=(i%5)+1,comment='滚动验证第%02d条：%s游览体验不错，环境安静。'%(i,spot or '景区')+('建筑细节值得欣赏。'*(i%4)),
            spot=spot,public=True,source='visitor_comment_area',votes={},replies=[]))
store._save_json('visitor_reviews.json',rows)
store._save_json('chat_logs.json',[dict(id='chat-%d'%i,date='2024-06-%02d'%i,timestamp='2024-06-%02d 12:00:00'%i,
 username='ui_visitor',user_message='山门历史建筑',assistant_reply='讲解验证',status='ok') for i in range(1,4)])
store._save_json('feedback.json',[dict(id='f-%d'%i,timestamp='2024-03-%02d 12:00:00'%i,username='ui_visitor',rating=i+2,comment='讲解详细') for i in range(1,4)])
print('FIXTURE_DATA='+str(store.DATA_DIR),flush=True)
from tools.enrich_work_feedback import enrich
enrich(store.DATA_DIR,'2026-10-22')
RequirementsTest.demo.queue().launch(server_name='127.0.0.1',server_port=7863,allowed_paths=['assets'])

