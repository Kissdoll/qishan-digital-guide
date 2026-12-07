"""补足最近 N 天每天指定数量的工作反馈示例；保留原记录，备份后原子写入。"""
import argparse
import hashlib
import json
import shutil
from collections import Counter
from datetime import date,datetime,timedelta
from pathlib import Path

SAMPLES = [
 ('手机端地图定位入口建议','功能建议','巡视时发现部分游客不容易找到地图定位按钮，建议增强入口提示。'),
 ('高峰时段讲解等待提示','使用体验','午间接待时讲解加载稍慢，希望等待期间显示处理进度。'),
 ('景点图片加载反馈','问题报错','弱网下山门图片偶尔未加载，建议增加重试提示和占位图。'),
 ('游客评论回复提醒','功能建议','希望收到游客回复后可以看到清晰的消息提醒，便于及时沟通。'),
 ('景区路线指引优化','功能建议','部分游客会漏看下一站指引，建议增加到达景点后的路线提示。'),
 ('后台时间筛选体验','使用体验','时间区间筛选更直观，希望选择日期后能保留最近一次查询范围。'),
 ('志愿者调度消息提示','功能建议','高峰时希望志愿者收到调度消息后能确认已读，方便安排岗位。'),
 ('语音讲解音量体验','使用体验','室外环境较嘈杂时语音偏小，建议提供更明显的音量调整提示。'),
 ('工作反馈进度同步','功能建议','希望处理状态更新后双方都能及时看到最新进度和处理记录。'),
 ('现场接待情况补充','其他','今日游客主要咨询游览路线与寺院建筑，建议在入口强化热门问答。'),
]

def enrich(data_dir, end_date=None, days=10, daily=3):
    root=Path(data_dir)
    end=date.fromisoformat(end_date) if isinstance(end_date,str) else (end_date or date.today())
    if not 1<=days<=366 or not 1<=daily<=20:
        raise ValueError('日期天数或每日数量超出范围')
    users=json.loads((root/'users.json').read_text(encoding='utf-8'))
    active=[(name,row) for name,row in users.items() if row.get('status','active')=='active' and row.get('id')]
    senders=[(name,row) for name,row in active if row.get('role') in ('staff','admin')]
    developers=[(name,row) for name,row in active if row.get('role')=='developer']
    if not senders or not developers:
        raise ValueError('需要有效的工作人员/管理员以及产品开发者账号')
    developer,dev=developers[0]
    target=root/'work_feedback.json'
    records=json.loads(target.read_text(encoding='utf-8')) if target.exists() else []
    if not isinstance(records,list):
        raise ValueError('原数据格式错误，未写入')
    counts=Counter(r.get('created_at','')[:10] for r in records
                   if r.get('recipient_id')==dev['id'] or not r.get('recipient_id'))
    ids={r['id'] for r in records}
    added=[]
    for day_index in range(days):
        day=end-timedelta(days=days-1-day_index)
        key_day=day.isoformat()
        needed=max(0,daily-counts[key_day])
        for slot in range(daily):
            if not needed:
                break
            key='demo-work-daily-'+hashlib.sha256((dev['id']+key_day+str(slot)).encode()).hexdigest()[:16]
            if key in ids:
                continue
            sample_index=day_index*daily+slot
            title,category,content=SAMPLES[sample_index%len(SAMPLES)]
            sender,account=senders[sample_index%len(senders)]
            status=('未接收','处理中','已处理')[sample_index%3]
            when=datetime.combine(day,datetime.min.time()).replace(hour=9+slot*3,minute=10+day_index)
            stamp=lambda minutes:(when+timedelta(minutes=minutes)).strftime('%Y-%m-%d %H:%M:%S')
            history=[dict(status='未接收',username=sender,timestamp=stamp(0))]
            messages=[]
            if status!='未接收':
                history.append(dict(status='处理中',username=developer,timestamp=stamp(10)))
                messages.extend([
                    dict(id=key+'-1',username=developer,role='developer',content='收到反馈，已核对现场操作流程，正在跟进。',timestamp=stamp(10)),
                    dict(id=key+'-2',username=sender,role=account['role'],content='补充：主要发生在现场接待时，请一并关注手机端体验。',timestamp=stamp(20))])
            if status=='已处理':
                history.append(dict(status='已处理',username=developer,timestamp=stamp(40)))
                messages.append(dict(id=key+'-3',username=developer,role='developer',content='调整已完成，现场复核通过，后续情况可继续在本条反馈中沟通。',timestamp=stamp(35)))
            added.append(dict(id=key,title=title,category=category,content=content,
                sender_username=sender,sender_id=account['id'],sender_role=account['role'],
                recipient_username=developer,recipient_id=dev['id'],recipient_role='developer',
                status=status,created_at=stamp(0),updated_at=stamp(40 if status=='已处理' else 20 if messages else 0),
                accepted_by=developer if messages else '',messages=messages,status_history=history,is_demo=True,
                demo_batch='daily-work-feedback-v1'))
            ids.add(key)
            needed-=1
    if added:
        if target.exists():
            backup=root/'backups'/('work-feedback-daily-'+datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
            backup.mkdir(parents=True)
            shutil.copy2(target,backup/target.name)
        temporary=target.with_suffix('.enrich.tmp')
        temporary.write_text(json.dumps(records+added,ensure_ascii=False,indent=2),encoding='utf-8')
        temporary.replace(target)
    return len(added)

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir',type=Path,default=Path(__file__).resolve().parents[1]/'data')
    parser.add_argument('--end-date',default=None)
    args=parser.parse_args()
    print('新增 %d 条工作反馈示例。'%enrich(args.data_dir,args.end_date))

