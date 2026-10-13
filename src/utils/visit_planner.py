"""Curated walking itineraries from existing scenic content, without invented roads."""
import html
import math
import json
from src.utils.recommendation import ROUTES, route_display_name
from src.utils.scenic_map_data import load_attractions

THEMES = {
    'ROUTE_001': ('沿建筑与文化脉络深入游览', '从入口空间进入主要殿宇，再追溯石松古寺的历史，最后在牌坊收束行程。适合愿意停下来观察建筑、阅读介绍的游客。', '逐站停留，先看建筑整体，再观察雕刻与匾额；殿内参观遵守现场提示。'),
    'ROUTE_002': ('观察自然与建筑的亲子行程', '以池畔观察作为开场，再从匾额、龙柱和建筑细节中寻找孩子容易理解的主题，控制讲解长度，多留互动时间。', '池边看护儿童；不把喂食或放生作为必选活动。五观堂以外观与斋堂文化介绍为主，用餐可另查看素食餐厅。'),
    'ROUTE_003': ('由全景到细节的摄影行程', '在入口记录建筑轮廓，在天王殿与大雄宝殿寻找线条和雕刻，再转向池畔环境与终点合影，形成不同尺度的照片组合。', '先拍全景、再拍细节；光线以当天现场为准。避让通道，尊重现场拍摄规定。'),
    'ROUTE_004': ('从礼佛空间回到历史根脉', '以大雄宝殿认识当下寺院格局，再到石松古寺关注历史遗存，最后通过牌坊理解整段游览的文化主题。', '减少单纯打卡，把时间留给文物和介绍阅读；遇到关闭区域只在允许范围内参观。'),
}

def choices():
    return [(route_display_name(r),r['id']) for r in ROUTES]

def overview():
    return '## 选择适合你的游览方式\n\n' + '\n\n'.join(
        f"### {r['name']}\n约 {r['hours']} 小时 · {len(r['stops'])} 站 · {r['target']}\n\n{THEMES[r['id']][1]}" for r in ROUTES)

def details(route_id):
    route=next((r for r in ROUTES if r['id']==route_id),None)
    if route is None: return overview()
    spots={s['name']:s for s in load_attractions()}
    title,intro,advice=THEMES[route_id]
    lines=[f"## {route['name']}", f"**{title}**", f"约 {route['hours']} 小时（含停留） · {len(route['stops'])} 站 · 适合：{route['target']}",intro,
           '**游览顺序**：'+' → '.join(s['spot'] for s in route['stops']), '**节奏建议**：'+advice]
    for i,stop in enumerate(route['stops'],1):
        spot=spots.get(stop['spot'],{})
        lines.extend([f"### {i}. {stop['spot']}",html.escape(spot.get('desc') or stop['tip'])])
    return '\n\n'.join(lines)

def distance(a,b):
    lat1,lon1,lat2,lon2=map(math.radians,[a[0],a[1],b[0],b[1]])
    d=math.sin((lat2-lat1)/2)**2+math.cos(lat1)*math.cos(lat2)*math.sin((lon2-lon1)/2)**2
    return 6371000*2*math.asin(min(1,math.sqrt(d)))

GPS_LOCATION = '我的实时位置'

def parse_location(raw):
    try:
        value=json.loads(raw) if isinstance(raw,str) else raw
        lat,lon=float(value['latitude']),float(value['longitude'])
        accuracy=float(value.get('accuracy',0))
        if not all(math.isfinite(x) for x in (lat,lon,accuracy)): return None
        if not (-90<=lat<=90 and -180<=lon<=180 and 0<=accuracy<=100000): return None
        return lat,lon,accuracy
    except (TypeError,ValueError,KeyError):
        return None

def location_status(raw):
    location=parse_location(raw)
    if location:
        lat,lon,accuracy=location
        spots=load_attractions()
        nearest=min(spots,key=lambda s:distance((lat,lon),s['geo']))
        metres=round(distance((lat,lon),nearest['geo']))
        return f'📍 已获取实际位置：{lat:.5f}, {lon:.5f}（精度约 {round(accuracy)} 米）。距{nearest["name"]}直线约 {metres} 米。可保留实时位置，或手动选择下方景点作为起点。'
    try:
        error=json.loads(raw or '{}').get('error','')
    except (ValueError,TypeError,AttributeError):
        error=''
    return html.escape(error) if error else '打开本页时会申请定位授权；也可点击「刷新我的位置」。未授权时可手动选择景点。'

def plan(route_id,current,location_raw=None):
    route=next((r for r in ROUTES if r['id']==route_id),None)
    spots={s['name']:s for s in load_attractions()}
    if not route: return '请选择上方的一条路线。'
    gps=parse_location(location_raw) if current==GPS_LOCATION else None
    if current==GPS_LOCATION and gps is None: return '尚未取得实际位置，请允许浏览器定位、点击「刷新我的位置」，或手动选择景点作为起点。'
    if not gps and current not in spots: return '请选择自己当前所在的景点，生成下一站建议。'
    origin=gps[:2] if gps else spots[current]['geo']
    names=[s['spot'] for s in route['stops'] if s['spot'] in spots]
    if not names: return '这条路线暂时没有可规划的景点。'
    if gps:
        index=min(range(len(names)),key=lambda i:distance(origin,spots[names[i]]['geo']))
        remaining=names[index:]
        reason='以实际定位坐标作为起点，先前往直线距离最近的路线站点，再按游览顺序继续；不会仅凭定位误差自动认定某站已经游览。'
        if distance(origin,spots[remaining[0]]['geo'])>5000:
            reason+=' 您目前距离景区较远，请先安排抵达景区的交通；以下为到达后的游览顺序。'
    elif current in names:
        index=names.index(current)
        remaining=names[index+1:]
        reason='从当前位置沿这条路线的既定顺序继续，已走过的前序站点不再重复安排。'
    else:
        index=min(range(len(names)),key=lambda i:distance(spots[current]['geo'],spots[names[i]]['geo']))
        remaining=names[index:]
        reason='当前位置不在这条路线中，先接入直线距离最近的路线站点，再沿既定顺序继续。前序站点本次暂不安排。'
    if not remaining:
        return f'## 你已到达路线最后一站：{html.escape(current)}\n\n本条路线没有下一站。可以选择另一条路线，或在景区地图查看山门返程方向。'
    target=remaining[0]
    metres=round(distance(origin,spots[target]['geo']))
    link=f'<a href="#spot-focus={html.escape(target,quote=True)}" data-spot="{html.escape(target,quote=True)}">在景区地图查看下一站：{html.escape(target)}</a>'
    return '\n\n'.join([f'## 下一站：{target}',f'**当前位置**：{current}',reason,
        '**建议顺序**：'+' → '.join([current]+remaining),f'当前位置与下一站的直线距离约 **{metres} 米**。',
        '**下一站看什么**：'+html.escape(spots[target].get('desc','')),link,
        '到达后更新「当前位置」，即可继续查看下一站。路线按景点顺序规划；直线距离不是实际步行里程，现场道路、开放区域和指示牌优先。'])
