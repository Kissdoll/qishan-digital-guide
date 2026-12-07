// 定位的权限失败、并发请求与账号切换；无浏览器定位、无网络。
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const script = fs.readFileSync(path.join(__dirname,'../assets/volunteer.js'),'utf8');
function fixture(secure=true) {
  let id='volunteer-a', onClick, success, failure, requests=0, millis=0, tick;
  const values=[];
  class Input {set value(value){this.saved=value;} get value(){return this.saved;}}
  const input=new Input(); input.tagName='TEXTAREA'; input.dispatchEvent=()=>values.push(JSON.parse(input.value));
  const message={textContent:''};
  const clock={dataset:{seconds:'3600'},textContent:''};
  const button={disabled:false};
  const document={
    querySelector:selector=>selector.includes('[data-vol-account]') ? (id ? {dataset:{volAccount:id}} : null) : input,
    getElementById:()=>message,
    querySelectorAll:()=>[clock],
    addEventListener:(_,fn)=>{onClick=fn;}
  };
  const window={isSecureContext:secure};
  const context={window,document,HTMLTextAreaElement:Input,HTMLInputElement:Input,
    navigator:{geolocation:{getCurrentPosition:(a,b,options)=>{
      requests++;success=a;failure=b;
      assert.equal(options.maximumAge,0);assert.equal(options.enableHighAccuracy,true);
    }}}, Event:class {}, setInterval:fn=>{tick=fn;},performance:{now:()=>millis}};
  vm.runInNewContext(script,context);
  return {click:()=>onClick({target:{closest:()=>button}}),values,message,clock,
    setAccount:value=>{id=value;}, requests:()=>requests,
    success:()=>success({coords:{latitude:25.99302,longitude:119.20857,accuracy:10},timestamp:123456}),
    fail:code=>failure({code}), tick:ms=>{millis=ms;tick();}};
}
let f=fixture();f.click();f.click();assert.equal(f.requests(),1);
f.success();assert.equal(f.values.length,1);assert.equal(f.values[0].timestamp,123456);
assert.equal(f.values[0].account_id,'volunteer-a');
f=fixture();f.click();f.setAccount('volunteer-b');f.success();assert.equal(f.values.length,0);
for (const code of [1,2,3]) {
  f=fixture();f.click();f.fail(code);assert.ok(f.values[0].error);
  assert.equal(f.values[0].latitude,undefined);
}
f=fixture(false);f.click();assert.equal(f.requests(),0);assert.match(f.values[0].error,/HTTPS/);
f=fixture();f.tick(0);assert.equal(f.clock.textContent,'01:00:00');
f.tick(2100);assert.equal(f.clock.textContent,'01:00:02');
console.log('志愿者前端：7 类定位与计时场景通过。');
