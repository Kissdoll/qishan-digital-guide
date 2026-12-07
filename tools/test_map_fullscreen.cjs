const fs=require('fs');
const vm=require('vm');
const assert=require('assert/strict');
const source=fs.readFileSync('assets/map_fullscreen.js','utf8');
const mapSource=fs.readFileSync('assets/scenic_map.html','utf8');
const appSource=fs.readFileSync('app_sadtalker.py','utf8');
const classList=()=>{
  const values=new Set();
  return {add:v=>values.add(v),remove:v=>values.delete(v),contains:v=>values.has(v),
    toggle(v,enabled){if(enabled===undefined)enabled=!values.has(v);enabled?values.add(v):values.delete(v);return enabled;}};
};
function fixture(native='supported'){
  const handlers={},changes=[],scrolls=[];
  let observer,frame;
  const root={classList:classList(),querySelector:()=>frame};
  const doc={documentElement:{classList:classList()},body:{classList:classList()},head:{appendChild(){}},
    createElement:()=>({}),getElementById:()=>root,
    addEventListener(name,fn){(handlers[name]??=[]).push(fn);},fullscreenElement:null};
  const emit=name=>{for(const fn of handlers[name]||[])fn({});};
  frame={isConnected:true,contentWindow:{setMapFullscreenState:value=>changes.push(value)}};
  if(native!=='unsupported')frame.requestFullscreen=async()=>{
    if(native==='rejected')throw Error('Not supported in this browser');
    doc.fullscreenElement=frame;emit('fullscreenchange');
  };
  doc.exitFullscreen=async()=>{doc.fullscreenElement=null;emit('fullscreenchange');};
  const win={scrollX:4,scrollY:280,dispatchEvent(){},scrollTo:(x,y)=>scrolls.push([x,y])};
  const context={window:win,document:doc,mapFullscreenCss:'test CSS',Event:class{},
    MutationObserver:class{constructor(fn){observer=fn;}observe(){}}};
  vm.runInNewContext(source,context);
  return {win,doc,root,frame,changes,scrolls,handlers,observer};
}

(async()=>{
  for(const mode of ['supported','unsupported','rejected']){
    const f=fixture(mode);
    await f.win.guideMapFullscreen.toggle();
    assert.equal(f.win.guideMapFullscreen.isActive(),true);
    assert.equal(f.root.classList.contains('is-map-fullscreen'),true);
    assert.equal(f.doc.body.classList.contains('guide-map-fullscreen-open'),true);
    assert.deepEqual(f.changes,[true]);
    await f.win.guideMapFullscreen.toggle();
    assert.equal(f.win.guideMapFullscreen.isActive(),false);
    assert.equal(f.doc.body.classList.contains('guide-map-fullscreen-open'),false);
    assert.deepEqual(f.changes,[true,false]);
    assert.deepEqual(f.scrolls,[[4,280]]);
    assert.equal(f.root.querySelector(),f.frame,'Do not replace/reload the map iframe');
  }
  let f=fixture();
  await f.win.guideMapFullscreen.toggle();
  await f.doc.exitFullscreen();
  assert.equal(f.win.guideMapFullscreen.isActive(),false,'Browser native exit clears scroll lock');
  f=fixture('unsupported');await f.win.guideMapFullscreen.toggle();
  f.frame.isConnected=false;f.observer();await Promise.resolve();
  assert.equal(f.win.guideMapFullscreen.isActive(),false,'Service refresh cannot leave a fixed shell');
  f=fixture('unsupported');await f.win.guideMapFullscreen.toggle();
  f.frame.getClientRects=()=>[];f.observer();await Promise.resolve();
  assert.equal(f.win.guideMapFullscreen.isActive(),false,'Hidden/logged-out pages release their scroll lock');
  f=fixture('unsupported');await f.win.guideMapFullscreen.toggle();
  for(const listener of f.handlers.click)listener({target:{closest:selector=>selector.includes('role')?{id:'scenic-map-tab-button'}:null}});
  assert.equal(f.win.guideMapFullscreen.isActive(),true,'Map tab itself does not exit fullscreen');
  for(const listener of f.handlers.click)listener({target:{closest:selector=>selector.includes('role')?{id:'other-tab'}:null}});
  await Promise.resolve();
  assert.equal(f.win.guideMapFullscreen.isActive(),false,'Navigation releases fullscreen');

  // Exercise the actual child controller without touching map mode or zoom.
  const child=mapSource.slice(mapSource.indexOf('function setMapFullscreenState('),mapSource.indexOf('let locationViewRequest = 0;'));
  const button={setAttribute(name,value){this[name]=value;}};
  let toggles=0,invalidates=0;
  const childContext={document:{documentElement:{classList:classList()},addEventListener(){}},
    window:{parent:{guideMapFullscreen:{toggle:async()=>{toggles++;}}}},
    $:()=>button,map:{invalidateSize(){invalidates++;},mode:'guide',zoom:1},requestAnimationFrame:fn=>fn()};
  vm.runInNewContext(child,childContext);
  childContext.window.setMapFullscreenState(true);
  assert.equal(button['aria-pressed'],'true');
  assert.equal(childContext.document.documentElement.classList.contains('map-fullscreen'),true);
  await button.onclick();assert.equal(toggles,1);
  childContext.window.setMapFullscreenState(false);
  assert.equal(button['aria-pressed'],'false');
  assert.equal(childContext.map.mode,'guide');assert.equal(childContext.map.zoom,1);assert.equal(invalidates,2);

  // The existing responsive measurement grows by exactly 30%, without feedback
  // from scroll position or fullscreen dimensions.
  const heightCode=appSource.slice(appSource.indexOf("    const isPhone = () => window.matchMedia('(max-width: 768px)')"),
    appSource.indexOf("  } catch (e) { console.warn('[map-h] 装不上'"));
  const properties=new Map(),events={};let phone=true,fullscreen=false;
  const hctx={console,Event:class{},setInterval(){},document:{documentElement:{style:{
    setProperty:(k,v)=>properties.set(k,v),removeProperty:k=>properties.delete(k)}},
    querySelector:()=>({getBoundingClientRect:()=>({top:200,width:390,height:800})})},
    window:{innerHeight:844,scrollY:100,matchMedia:()=>({matches:phone}),
      guideMapFullscreen:{isActive:()=>fullscreen},addEventListener:(type,fn)=>{events[type]=fn;}}};
  vm.runInNewContext(heightCode,hctx);
  const expected=Math.round(Math.max(844-300,844*.98)*1.3)+'px';
  assert.equal(properties.get('--map-h'),expected);
  fullscreen=true;hctx.window.innerHeight=900;events.resize();
  assert.equal(properties.get('--map-h'),expected);
  fullscreen=false;phone=false;events.resize();assert.equal(properties.has('--map-h'),false);
  console.log('PASS: +30% mobile height, native/rejected/unsupported fullscreen, native exit, navigation, map refresh, preserved map view');
})().catch(error=>{console.error(error);process.exitCode=1;});
