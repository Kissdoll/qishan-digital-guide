const fs = require('fs');
const vm = require('vm');
const assert = require('assert/strict');
const script = fs.readFileSync('assets/mobile_experience.js','utf8');
function fixture(secure=true) {
  const events = {}, published=[], painted=[];
  let success, failure;
  class Input { set value(v){this.v=v;} get value(){return this.v;} dispatchEvent(){published.push(JSON.parse(this.v));} }
  const input=new Input(); input.tagName='INPUT';
  const frame={setUserLocation:(p,center)=>{painted.push({p,center});return true;},clearUserLocation(){},showBanner(){}};
  const context={window:{isSecureContext:secure},document:{querySelector:s=>s.includes('visitor-location')?input:{contentWindow:frame},addEventListener:(name,fn)=>{(events[name]??=[]).push(fn);}},
    HTMLInputElement:Input,HTMLTextAreaElement:Input,Event:class{},navigator:{geolocation:{getCurrentPosition:(ok,err)=>{success=ok;failure=err;}}},setInterval(){},Date,JSON};
  vm.runInNewContext(script,context);
  return {context,published,painted,success:p=>success(p),failure:e=>failure(e)};
}
let f=fixture(); f.context.window.guideLocation.request(true,true);
f.success({coords:{latitude:26,longitude:119,accuracy:8}});
assert.equal(f.published.at(-1).latitude,26); assert.equal(f.painted.at(-1).center,true);
f.context.window.guideLocation.request(true,false); f.failure({code:1});
assert.match(f.published.at(-1).error,/未获得定位权限/);
f=fixture(false); f.context.window.guideLocation.request(); assert.match(f.published.at(-1).error,/HTTPS/);
// Background GPS marks the location without moving the temple view.
f=fixture(); f.context.window.guideLocation.request(false,false);
f.success({coords:{latitude:26,longitude:119,accuracy:8}});
assert.equal(f.painted.at(-1).center,false);
// A locate click during an in-flight background request must still center.
f=fixture(); f.context.window.guideLocation.request(false,false);
f.context.window.guideLocation.request(true,true);
f.success({coords:{latitude:26,longitude:119,accuracy:8}});
assert.equal(f.painted.at(-1).center,true);
// Returning to the temple cancels a late GPS response's camera movement.
f=fixture(); f.context.window.guideLocation.request(true,true);
f.context.window.guideLocation.cancelCenter();
f.success({coords:{latitude:26,longitude:119,accuracy:8}});
assert.equal(f.painted.at(-1).center,false);
// Exercise the actual map adapter with a small Leaflet test double.
const html=fs.readFileSync('assets/scenic_map.html','utf8');
const adapter=html.slice(html.indexOf('let visitorPosition = null;'),html.indexOf('function switchMode(next)'));
const calls=[];
const locateButton={classList:{toggle:(name,on)=>{locateButton.on=on;}},setAttribute:(name,value)=>{locateButton[name]=value;}};
const ctx={map:{removeLayer(){},setView:(ll,z)=>calls.push(['view',ll,z])},mode:'geo',
 $:id=>id==='btnLocate'?locateButton:null,
 L:{circle:(ll,opts)=>({ll,opts}),circleMarker:(ll,opts)=>({ll,opts,bindTooltip(){return this;}}),layerGroup:layers=>({addTo(){calls.push(['layers',layers]);return this;}})},switchMode(){},Number,Math};
vm.runInNewContext(adapter,ctx);
ctx.setUserLocation({latitude:26,longitude:119,accuracy:8},true);
assert.equal(calls[0][1][0].opts.radius,8); assert.equal(calls[1][1][0],26);
assert.equal(locateButton['aria-pressed'],'true');
ctx.clearUserLocation();
assert.equal(locateButton['aria-pressed'],'false');
const handlers=html.slice(html.indexOf('let locationViewRequest = 0;'),html.indexOf("$('btnLocate').onclick"));
const buttons={btnGeo:{}};
const centerCalls=[];
const handlerContext={$:id=>buttons[id],window:{parent:{guideLocation:{cancelCenter:()=>centerCalls.push('cancel')}}},
  switchMode:m=>centerCalls.push(m),map:{setView:(ll,z)=>centerCalls.push([ll,z])},CONFIG:{CENTER:[25.99339,119.20876],ZOOM:17}};
vm.runInNewContext(handlers,handlerContext);
buttons.btnGeo.onclick();
assert.equal(centerCalls[0],'cancel'); assert.equal(centerCalls[1],'geo');
assert.deepEqual(centerCalls[2],[[25.99339,119.20876],17]);
console.log('PASS: GPS success, denied permission, insecure origin, accuracy marker, map centering.');
