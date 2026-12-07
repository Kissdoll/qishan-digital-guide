"""Curated walking itineraries from existing scenic content, without invented roads."""
import html
import math
import json
from src.utils.recommendation import ROUTES, route_display_name, current_routes
from src.utils.scenic_map_data import load_attractions

def choices():
    return [(route_display_name(r),r['id']) for r in current_routes()]

def overview():
    routes = current_routes()
    if not routes:
        return '## 暂无游览路线\n\n景区尚未发布游览路线。'
    return '## 选择适合你的游览方式\n\n' + '\n\n'.join(
        f"### {html.escape(r['name'])}\n约 {r['hours']} 小时 · {len(r['stops'])} 站 · {html.escape(r['target'])}\n\n{html.escape(r['intro'])}" for r in routes)

def details(route_id):
    route=next((r for r in current_routes() if r['id']==route_id),None)
    if route is None: return overview()
    spots={s['name']:s for s in load_attractions()}
    title,intro,advice=(html.escape(route[k]) for k in ('headline','intro','advice'))
    lines=[f"## {html.escape(route['name'])}", f"**{title}**", f"约 {route['hours']} 小时（含停留） · {len(route['stops'])} 站 · 适合：{html.escape(route['target'])}",intro,
           '**游览顺序**：'+' → '.join(html.escape(s['spot']) for s in route['stops']), '**节奏建议**：'+advice]
    for i,stop in enumerate(route['stops'],1):
        spot=spots.get(stop['spot'],{})
        lines.extend([f"### {i}. {html.escape(stop.get('as') or stop['spot'])}",
                      '**本路线讲解要点**：'+html.escape(stop['tip']),
                      html.escape(spot.get('desc') or '')])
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
        spots=[s for s in load_attractions() if s.get('geo')]
        if not spots:
            return '已取得当前位置。当前景区尚未录入景点经纬度，暂不提供距离和最近站点。'
        nearest=min(spots,key=lambda s:distance((lat,lon),s['geo']))
        metres=round(distance((lat,lon),nearest['geo']))
        return f'📍 已获取实际位置：{lat:.5f}, {lon:.5f}（精度约 {round(accuracy)} 米）。距{nearest["name"]}直线约 {metres} 米。可保留实时位置，或手动选择下方景点作为起点。'
    try:
        error=json.loads(raw or '{}').get('error','')
    except (ValueError,TypeError,AttributeError):
        error=''
    return html.escape(error) if error else '打开本页时会申请定位授权；也可点击「刷新我的位置」。未授权时可手动选择景点。'

def plan_data(route_id, current, location_raw=None):
    route=next((r for r in current_routes() if r['id']==route_id),None)
    spots={s['name']:s for s in load_attractions()}
    if not route: return dict(status='missing', message='请选择上方的一条路线。')
    gps=parse_location(location_raw) if current==GPS_LOCATION else None
    if current==GPS_LOCATION and gps is None: return dict(status='missing', message='尚未取得实际位置，请定位或手动选择景点作为起点。')
    if not gps and current not in spots: return dict(status='missing', message='请选择自己当前所在的景点，生成下一站建议。')
    origin=gps[:2] if gps else spots[current].get('geo')
    names=[s['spot'] for s in route['stops'] if s['spot'] in spots]
    if not names: return dict(status='missing', message='这条路线暂时没有可规划的景点。')
    if origin is None or any(not spots[name].get('geo') for name in names):
        return dict(status='sequence', stops=names, message='景点经纬度暂未完整录入，当前仅展示既定顺序。')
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
        return dict(status='complete', current=current, message='本条路线没有下一站。可以选择另一条路线，或在景区地图查看山门返程方向。')
    target=remaining[0]
    metres=round(distance(origin,spots[target]['geo']))
    return dict(status='ready', current=current, next=target, metres=metres, stops=remaining,
                description=spots[target].get('desc') or '', message=reason)


def plan(route_id, current, location_raw=None):
    result = plan_data(route_id, current, location_raw)
    status = result['status']
    if status == 'missing':
        return result['message']
    if status == 'sequence':
        return '## 游览顺序\n\n' + ' → '.join(map(html.escape, result['stops'])) + '\n\n' + result['message']
    if status == 'complete':
        return f"## 你已到达路线最后一站：{html.escape(current)}\n\n{result['message']}"
    target = result['next']
    link=f'<a href="#spot-focus={html.escape(target,quote=True)}" data-spot="{html.escape(target,quote=True)}">在景区地图查看下一站：{html.escape(target)}</a>'
    return '\n\n'.join([f'## 下一站：{html.escape(target)}',f'**当前位置**：{html.escape(current)}',result['message'],
        '**建议顺序**：'+' → '.join(map(html.escape, [current]+result['stops'])),f"当前位置与下一站的直线距离约 **{result['metres']} 米**。",
        '**下一站看什么**：'+html.escape(result['description']),link,
        '到达后更新「当前位置」，即可继续查看下一站。路线按景点顺序规划；直线距离不是实际步行里程，现场道路、开放区域和指示牌优先。'])
