// Run the real embedded Leaflet controller with a deterministic browser/map double.
const fs = require('fs');
const vm = require('vm');
const assert = require('assert');
const cases = JSON.parse(fs.readFileSync(0, 'utf8'));

(async () => {
  for (const test of cases) {
    const nodes = new Map(), timers = [];
    let currentMap, fetches = 0;
    const node = id => {
      if (!nodes.has(id)) nodes.set(id, {value:'',textContent:'',clientWidth:900,clientHeight:600,
        classList:{toggle(){}}, style:{}});
      return nodes.get(id);
    };
    const layer = () => ({on(){return this;},addTo(){return this;},bindTooltip(){return this;},openTooltip(){return this;}});
    const views = new Proxy({}, {
      get(object,key){return object[key] || test.remembered;},
      set(object,key,value){object[key]=value;return true;}
    });
    const context = {console,AbortController,window:{parent:{guidePointViews:views,document:{getElementById:node}}},
      document:{getElementById:node,createElement:()=>({}),addEventListener(){},fullscreenEnabled:false},
      ResizeObserver:class{observe(){}},
      setTimeout(fn,delay){if(delay===0)timers.push(fn);return timers.length;},clearTimeout(){},
      fetch:async()=>{fetches++;throw Error('Geocoder offline');},
      L:{CRS:{EPSG3857:{},Simple:{}},tileLayer:layer,layerGroup:layer,circleMarker:layer,imageOverlay:layer,
        map(){
          currentMap={center:[0,0],zoom:0,handlers:{},
            setView(center,zoom){this.center=Array.from(center);this.zoom=zoom;this.handlers.moveend?.();return this;},
            getCenter(){return {lat:this.center[0],lng:this.center[1]};},getZoom(){return this.zoom;},
            on(event,fn){this.handlers[event]=fn;return this;},invalidateSize(){},remove(){},removeLayer(){},
            fitBounds(){return this;},panTo(center){this.center=Array.from(center);return this;}};
          return currentMap;
        }}};
    vm.createContext(context);
    vm.runInContext(test.script,context);
    for (const timer of timers) await timer();
    assert.deepStrictEqual(currentMap.center,test.center,test.name);
    assert.equal(currentMap.zoom,test.zoom,test.name);
    assert.equal(fetches,0,'Known/saved locations must not depend on the geocoder');
    assert.equal(context.window.readPointDraft(),null,'Focusing must not create a saved-coordinate draft');
    currentMap.setView([35,105],4);
    context.window.focusSelectedPoint();
    assert.deepStrictEqual(currentMap.center,test.center,'Reopen/refocus must leave the nationwide overview');
    currentMap.handlers.click({latlng:{lat:26.033,lng:119.207}});
    const draft=context.window.readPointDraft();
    assert.equal(draft.kind,'geo');
    currentMap.setView([35,105],4);
    context.window.focusSelectedPoint();
    assert.deepStrictEqual(currentMap.center,Array.from(draft.value),'Do not lose an unsaved click when reopening');
  }
  console.log('PASS: selected coordinates, nationwide cache, offline campus viewport, refocus, preserved draft');
})().catch(error=>{console.error(error);process.exitCode=1;});
