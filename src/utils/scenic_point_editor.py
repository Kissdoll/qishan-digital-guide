"""Developer map marking UI; coordinates are saved only after explicit submission."""
import html
import json
import math

from src.utils import scenic_sites as sites


def initial_view(site):
    """A coarse viewport reference, never an inferred or saved spot coordinate."""
    # Amap's campus POI (https://ditu.amap.com/place/B024F055FS) is near
    # 26.028,119.210. Round to a campus-area view at zoom 15, not a spot pin.
    # Match the campus identity as well as its ID, so edited/reused profiles
    # cannot inherit an unrelated location. Existing spot coordinates win in JS.
    if (site.get('id') == sites.CAMPUS_ID and '福建师范大学' in site.get('name', '')
            and '旗山' in site.get('name', '') and '乌龙江中大道18号' in site.get('address', '')):
        return dict(center=[26.03, 119.21], zoom=15, label='福建师范大学旗山校区范围')
    return None


def save_point(user, site_id, version, spot_id, draft):
    sites.require_developer(user)
    site = sites.editable_site(site_id)
    if site['version'] != version:
        raise ValueError('景区资料已更新，请重新加载后标点。')
    if isinstance(draft, str):
        try:
            draft = json.loads(draft)
        except (TypeError, ValueError):
            raise ValueError('请先在地图上点击需要标注的位置。') from None
    if not isinstance(draft, dict) or draft.get('site_id') != site_id or draft.get('spot_id') != spot_id:
        raise ValueError('标点与当前景区或景点不一致，请重新选择景点后标注。')
    kind = draft.get('kind')
    if kind not in ('geo', 'px') or draft.get('version') != version:
        raise ValueError('标点资料已失效，请重新点击地图。')
    value = draft.get('value')
    if value is not None:
        if not isinstance(value, list) or len(value) != 2:
            raise ValueError('请先点击地图上的一个位置。')
        try:
            value = list(map(float, value))
        except (TypeError, ValueError):
            raise ValueError('无效的地图位置。') from None
        if not all(math.isfinite(v) for v in value):
            raise ValueError('无效的地图位置。')
        if kind == 'px':
            size = site.get('guide_size') or []
            if not site.get('guide_image') or len(size) != 2:
                raise ValueError('请先上传并保存导览图，再标注导览图位置。')
            if any(not 0 <= v <= bound for v, bound in zip(value, size)):
                raise ValueError('标点超出导览图边界，请在图内重新点击。')
    spot = next((s for s in site['spots'] if s['id'] == spot_id), None)
    if spot is None:
        raise ValueError('请先选择一个已保存的景点。')
    spot[kind] = value
    site['content_managed'] = True
    return sites.save_site(user, site_id, site, version)


def editor_html(site, spot_id):
    if not site.get('id') or not spot_id:
        return '<p>请先保存景点，并在上方选择需要标点的景点。</p>'
    if spot_id not in {s.get('id') for s in site.get('spots', [])}:
        return '<p>所选景点已不存在，请重新加载景区资料。</p>'
    data = {key: site.get(key) for key in ('id', 'version', 'name', 'address', 'guide_image', 'guide_size')}
    data['selected'] = spot_id
    data['initial_view'] = initial_view(site)
    data['spots'] = [{key: s.get(key) for key in ('id', 'name', 'geo', 'px')} for s in site.get('spots', [])]
    payload = json.dumps(data, ensure_ascii=False).replace('<', '\\u003c')
    source = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<style>__LEAFLET_CSS__</style>
<style>html,body{margin:0;height:100%;font:14px system-ui;color:#34384f}*{box-sizing:border-box}
body{display:flex;flex-direction:column}html:fullscreen{background:white}
.bar{display:flex;gap:8px;flex-wrap:wrap;padding:10px;background:#f5f6fe;align-items:center}
button,input{font:inherit;border:1px solid #d7d9e9;border-radius:7px;padding:8px;background:white}
button{cursor:pointer}button.on{background:#7561c7;color:white}button:disabled{opacity:.45;cursor:default}
input{flex:1;min-width:140px}.bar,.hint,.map-state{flex:none}.hint{padding:8px 12px;min-height:40px;background:#fff}
.map-state{padding:7px 12px;background:#f5f6fe;color:#625b7e}.map-state.error{background:#fff0e8;color:#9c4828}
#map{flex:1;min-height:0;width:100%;background:#eef0f7}.leaflet-container{font:14px system-ui}</style></head><body>
<div class="bar"><button id="geo">真实地图标点</button><button id="px">导览图标点</button>
<input id="query" aria-label="查找地图位置" placeholder="输入景区、地址或地名，仅用于移动地图视野">
<button id="search">查找位置</button><button id="focus">定位所选景点</button><button id="retry">重新加载底图</button><button id="expand">放大查看</button></div><div id="hint" class="hint"></div><div id="map-state" class="map-state" role="status"></div><div id="map"></div>
<script src="/file=assets/leaflet.js"></script><script>
const site=__DATA__;
const selected=site.spots.find(s=>s.id===site.selected);
// Keep the editor mode and viewport across a save/clear that replaces this iframe.
const views=window.parent.guidePointViews||(window.parent.guidePointViews={});
const places=window.parent.guidePlaceLookups||(window.parent.guidePlaceLookups={});
const viewKey=JSON.stringify([site.id,site.selected,selected.geo,selected.px,site.name,site.address,site.guide_image,site.guide_size]);
let remembered=views[viewKey];
let map=null, layer=null, base=null, draft=null, autoAttempted=false, interaction=0;
let mode=remembered?.mode||(selected?.geo?'geo':(site.guide_image?'px':'geo'));
const hint=document.getElementById('hint');
const mapState=document.getElementById('map-state');
const guideSize=site.guide_size||[];
const hasGuide=!!site.guide_image&&guideSize.length===2;
document.getElementById('px').disabled=!hasGuide;
document.getElementById('px').title=hasGuide?'在景区导览图上标点':'当前景区尚未上传导览图，请先上传并保存；仍可使用真实地图标点';
window.readPointDraft=()=>draft;
function label(text){const el=document.createElement('span');el.textContent=text;return el;}
function locationOf(spot){if(mode==='geo')return spot.geo;return spot.px?[guideSize[1]-spot.px[1],spot.px[0]]:null;}
function mapStatus(text,error=false){mapState.textContent=text;mapState.classList.toggle('error',error);}
function focusSelectedPoint(){
 if(!map)return false;
 if(draft?.kind===mode&&draft.value){
  const value=draft.value;map.setView(mode==='geo'?value:[guideSize[1]-value[1],value[0]],map.getZoom());return true;
 }
 if(mode==='geo'){
  const center=selected.geo||site.spots.find(s=>s.geo)?.geo||site.initial_view?.center;
  if(!center)return false;
  map.setView(center,selected.geo?17:(site.spots.some(s=>s.geo)?17:site.initial_view.zoom));return true;
 }
 const position=locationOf(selected);if(position)map.panTo(position);return true;
}
window.focusSelectedPoint=()=>{if(map)map.invalidateSize();return focusSelectedPoint();};
function loadBase(){
 if(!map||mode!=='geo')return;
 if(base)map.removeLayer(base);
 let loaded=0,failed=0;
 const tile=L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',{maxZoom:19,attribution:'&copy; OpenStreetMap contributors'});
 base=tile;
 const update=()=>{if(base!==tile||mode!=='geo')return;
  if(failed)mapStatus('部分或全部底图加载失败，请点击“重新加载底图”重试。也可上传并保存景区导览图后标点。',true);
  else if(loaded)mapStatus(hasGuide?'底图已加载。':'底图已加载；当前景区尚未上传导览图，可先在真实地图标点。');};
 tile.on('loading',()=>{loaded=0;failed=0;mapStatus('正在加载真实地图底图…');});
 tile.on('tileload',()=>{loaded++;update();});tile.on('tileerror',()=>{failed++;update();});
 tile.addTo(map);
 setTimeout(()=>{if(base===tile&&mode==='geo'&&!loaded)mapStatus('底图加载较慢或网络不可用，请点击“重新加载底图”重试。',true);},10000);
}
function render(){
 // Tabs/accordions start hidden. Wait for a real viewport before fitting the
 // image; a zero-sized container would cache an unusably small initial zoom.
 const container=document.getElementById('map');
 if(!container.clientWidth||!container.clientHeight)return;
 if(typeof L==='undefined'){mapStatus('地图组件加载失败，请关闭窗口后重试。',true);return;}
 if(map)map.remove();
 base=null;
 draft=null;
 const geos=site.spots.map(s=>s.geo).filter(Boolean);
 const locate=mode==='geo'&&!geos.length&&!site.initial_view&&!remembered?.positioned&&!autoAttempted;
 map=L.map('map',{crs:mode==='geo'?L.CRS.EPSG3857:L.CRS.Simple,minZoom:mode==='geo'?2:-5,maxZoom:22,
  zoomSnap:mode==='geo'?1:0,zoomDelta:mode==='geo'?1:.25});
 if(mode==='geo'){
  const center=selected.geo||geos[0]||site.initial_view?.center||[35,105];
  map.setView(center,selected.geo||geos.length?17:(site.initial_view?.zoom||4));
  loadBase();
 }else{
  mapStatus('正在加载导览图…');
  const bounds=[[0,0],[guideSize[1],guideSize[0]]];
  const image=L.imageOverlay('/file=assets/'+site.guide_image,bounds);
  image.on('load',()=>mapStatus('导览图已加载。')).on('error',()=>mapStatus('导览图加载失败，请检查已保存的图片，或切换真实地图。',true));
  image.addTo(map);map.fitBounds(bounds,{padding:[16,16]});
 }
 if(remembered?.mode===mode&&remembered.center&&(mode!=='geo'||(!selected.geo&&remembered.positioned)))
  map.setView(remembered.center,remembered.zoom);
 const renderedMode=mode;
 function remember(){const center=map.getCenter();remembered=views[viewKey]={mode:renderedMode,center:[center.lat,center.lng],zoom:map.getZoom(),positioned:renderedMode!=='geo'||map.getZoom()>4||!!remembered?.positioned};}
 map.on('moveend',remember);remember();
 map.on('dragstart zoomstart',()=>{interaction++;});
 layer=L.layerGroup().addTo(map);
 for(const spot of site.spots){const pos=locationOf(spot);if(!pos)continue;
  L.circleMarker(pos,{radius:spot.id===site.selected?9:6,color:spot.id===site.selected?'#d04f44':'#7561c7',fillOpacity:.85}).addTo(layer).bindTooltip(label(spot.name));
 }
 document.getElementById('geo').classList.toggle('on',mode==='geo');
 document.getElementById('px').classList.toggle('on',mode==='px');
 document.getElementById('query').disabled=mode!=='geo';document.getElementById('search').disabled=mode!=='geo';
 document.getElementById('retry').disabled=mode!=='geo';
 hint.textContent='当前景点：'+selected.name+'。点击'+(mode==='geo'?'真实地图':'导览图')+'选择位置，然后点击下方“保存当前标点”。';
 if(mode==='geo'&&!selected.geo){
  hint.textContent+=geos.length||site.initial_view?' 尚未标点，已显示所属景区附近；请点击该景点的准确位置。':' 尚未标点，可先查找景区地址。';
 }
 let preview=null;
 map.on('click',event=>{
  interaction++;
  const value=mode==='geo'?[event.latlng.lat,event.latlng.lng]:[event.latlng.lng,guideSize[1]-event.latlng.lat];
  if(mode==='px'&&(value[0]<0||value[1]<0||value[0]>guideSize[0]||value[1]>guideSize[1])){hint.textContent='请点击导览图以内的位置。';return;}
  draft={site_id:site.id,spot_id:site.selected,version:site.version,kind:mode,value:value.map(v=>Math.round(v*1e7)/1e7)};
  if(preview)map.removeLayer(preview);
  preview=L.circleMarker(event.latlng,{radius:10,color:'#e95542',fillOpacity:.8}).addTo(map).bindTooltip(label(selected.name+' · 待保存')).openTooltip();
  hint.textContent=selected.name+'：已选择'+(mode==='geo'?'真实地图':'导览图')+'位置，点击下方“保存当前标点”生效。';
 });
 setTimeout(()=>map.invalidateSize(),100);
 if(locate){autoAttempted=true;setTimeout(()=>search(true),0);}
}
new ResizeObserver(()=>{if(map)map.invalidateSize();else render();}).observe(document.getElementById('map'));
const expand=document.getElementById('expand');
expand.hidden=!document.fullscreenEnabled;
expand.onclick=async()=>{try{if(document.fullscreenElement)await document.exitFullscreen();else await document.documentElement.requestFullscreen();}catch(error){hint.textContent='无法进入全屏，可继续在下方大地图中标点。';}};
document.addEventListener('fullscreenchange',()=>{expand.textContent=document.fullscreenElement?'退出全屏':'放大查看';});
document.addEventListener('keydown',event=>{if(event.key==='Escape'&&!document.fullscreenElement){event.preventDefault();window.parent.document.getElementById('scenic-site-marker-close')?.click();}});
document.getElementById('geo').onclick=()=>{mode='geo';render();};
document.getElementById('px').onclick=()=>{if(hasGuide){mode='px';render();}};
async function search(automatic=false){
 const q=document.getElementById('query').value.trim();if(!q||mode!=='geo')return;
 const targetMap=map,started=interaction,controller=new AbortController();
 const timeout=setTimeout(()=>controller.abort(),8000);
 const button=document.getElementById('search');button.disabled=true;hint.textContent=automatic?'正在查找景区位置，查找结果仅用于移动地图视野…':'正在查找位置…';
 try{let hits;
  const queries=automatic?[...new Set([site.address,site.name].filter(Boolean))]:[q];
  for(const query of queries){
   hits=places[query];
   if(!hits){const response=await fetch('https://nominatim.openstreetmap.org/search?format=json&limit=1&q='+encodeURIComponent(query),{signal:controller.signal});
    if(!response.ok)throw Error('search');hits=await response.json();}
   if(Array.isArray(hits)&&hits.length){places[query]=hits;break;}
  }
  if(map!==targetMap||mode!=='geo'||(automatic&&(draft||interaction!==started)))return;
  if(!Array.isArray(hits)||!hits.length){hint.textContent='未找到该位置，可尝试完整地址或手动移动地图。';return;}
  const lat=Number(hits[0].lat),lon=Number(hits[0].lon);if(!Number.isFinite(lat)||!Number.isFinite(lon)||Math.abs(lat)>90||Math.abs(lon)>180)throw Error('position');
  const bounds=(hits[0].boundingbox||[]).map(Number);
  if(bounds.length===4&&bounds.every(Number.isFinite)&&bounds[0]<bounds[1]&&bounds[2]<bounds[3]&&bounds[1]-bounds[0]<1&&bounds[3]-bounds[2]<1)
   targetMap.fitBounds([[bounds[0],bounds[2]],[bounds[1],bounds[3]]],{padding:[24,24],maxZoom:17});
  else targetMap.setView([lat,lon],17);
  hint.textContent='已定位到景区附近，请点击“'+selected.name+'”的准确位置，再保存当前标点。查找结果尚未保存为景点坐标。';
 }catch(error){if(map===targetMap&&mode==='geo'&&(!automatic||(!draft&&interaction===started)))hint.textContent='地图位置查找暂不可用，可点击“查找位置”重试，或手动缩放、拖动地图定位。';}
 finally{clearTimeout(timeout);button.disabled=mode!=='geo';}
}
document.getElementById('search').onclick=()=>search(false);
document.getElementById('focus').onclick=()=>{if(!focusSelectedPoint())search(true);};
document.getElementById('retry').onclick=()=>{if(map&&mode==='geo'){map.invalidateSize();loadBase();}};
document.getElementById('query').value=__QUERY__;
document.getElementById('query').onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();search();}};
if(typeof L==='undefined')hint.textContent='地图组件加载失败，请刷新后重试。';else render();
</script></body></html>"""
    # Gradio's /file CSS response may be served as an attachment. Embed the
    # bundled CSS so panes, image overlays and SVG markers share one coordinate plane.
    css = (sites.ROOT / 'assets' / 'leaflet.css').read_text(encoding='utf-8')
    source = source.replace('__LEAFLET_CSS__', css).replace('__QUERY__', json.dumps(site.get('address') or site.get('name', ''), ensure_ascii=False).replace('<', '\\u003c')).replace('__DATA__', payload)
    return '<iframe title="开发人员手动标点" allowfullscreen srcdoc="' + html.escape(source, quote=True) + '" style="display:block;width:100%;height:clamp(720px,86vh,1000px);border:1px solid #e0dfed;border-radius:12px"></iframe>'


CAPTURE_DRAFT = """(user, site, version, spot, raw, modalSpot) => {
 const frame=document.querySelector('#scenic-site-marker iframe');
 let draft=null;try {draft=frame?.contentWindow?.readPointDraft?.();} catch(error) {}
 return [user,site,version,spot,JSON.stringify(draft),modalSpot];
}"""
