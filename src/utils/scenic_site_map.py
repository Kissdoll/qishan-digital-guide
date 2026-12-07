"""Map rendering for saved service areas without inventing missing positions."""
import html
import json
import re


def site_information(site):
    fields = [('景区简介', 'intro'), ('地址', 'address'), ('开放与预约', 'opening'), ('票务', 'tickets'),
              ('交通', 'transport'), ('联系方式', 'contact'), ('参观须知', 'rules')]
    rows = ''.join('<p><b>' + label + '：</b>' + html.escape(site[key]).replace('\n', '<br>') + '</p>'
                   for label, key in fields if site.get(key))
    return ('<details style="padding:14px 20px;background:#f7f8ff;border-radius:12px;margin-bottom:12px">'
            '<summary>' + html.escape(site['name']) + ' · 景区资料与参观信息</summary>' + rows + '</details>')


def pending_map(site, spots):
    name = html.escape(site['name'])
    cards = []
    for spot in spots:
        images = spot.get('images', [spot['img']] if spot.get('img') else [])
        photo = '<div style="display:flex;gap:8px;overflow:auto">' + ''.join(
            '<img style="width:100%;height:170px;object-fit:contain;border-radius:10px;flex:none" src="/file=assets/' +
            html.escape(image, quote=True) + '">' for image in images) + '</div>' if images else ''
        cards.append('<article style="padding:18px;border:1px solid #e2e5f0;border-radius:14px;background:white">' +
                     photo + '<h3>' + html.escape(spot['name']) + '</h3><p>' +
                     html.escape(spot.get('desc') or '景点介绍待补充。') + '</p><small>地图点位待补充</small></article>')
    return site_information(site) + ('<section style="padding:24px;background:#f5f6ff;border-radius:16px">'
            f'<h2>{name}</h2><p>地图资料待补充。景点介绍可以查看，暂不显示定位和实际距离。</p>'
            '<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:16px">' +
            ''.join(cards) + '</div></section>')


def configure_map(source, site, spots):
    geos = [s['geo'] for s in spots if s.get('geo')]
    center = [sum(g[i] for g in geos) / len(geos) for i in range(2)] if geos else [0, 0]
    source = re.sub(r'CENTER:\s*\[[^\]]*\]', 'CENTER: ' + json.dumps(center), source, count=1)
    size = site.get('guide_size') or [1000, 1000]
    source = re.sub(r'GUIDE_SIZE:\s*\[[^\]]*\]', 'GUIDE_SIZE: ' + json.dumps(size), source, count=1)
    source = source.replace("ASSET_BASE + 'scenic_map.jpg'", 'ASSET_BASE + ' + json.dumps(site.get('guide_image', '')))
    source = source.replace('福州·旗山万佛寺', html.escape(site['name'])).replace('旗山万佛寺', html.escape(site['name']))
    if not site.get('guide_image'):
        source = source.replace('</head>', '<style>#btnGuide{display:none!important}</style></head>')
    elif not geos:
        source = source.replace("let mode = 'geo';", "let mode = 'guide';")
        source = source.replace('</head>', '<style>#btnGeo{display:none!important}</style></head>')
    source = source.replace('还没有坐标。点左下角「坐标标定模式」，', '还没有坐标。请由开发人员在景区管理中心补充，')
    source = source.replace('在图上点一下它的位置就能定位了。', '保存点位后即可定位。')
    source = source.replace("if (!vec) { showBanner('还没填天地图 key —— 打开本文件顶部 CONFIG.TK 填进去即可', true); return; }",
                            """if (!vec) {
      const fallback = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',
        {maxZoom:19, attribution:'&copy; OpenStreetMap contributors'});
      layerGroup=L.layerGroup([fallback]).addTo(map);
      fallback.on('tileerror',()=>showBanner('地图底图暂未加载，请检查网络或切换导览图。', !!GUIDE_IMAGE));
      return;
    }""")
    return source
