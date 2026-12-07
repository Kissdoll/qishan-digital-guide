const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = fs.readFileSync(path.resolve(__dirname, '../miniprogram/pages/login/index.js'), 'utf8');
const flush = () => new Promise(setImmediate);
function fixture(mode = 'live') {
  const calls = [], timers = new Map();
  let definition, token = '', timerId = 0;
  const f = { calls, timers, navigations: 0, loginCalls: 0,
    login(options) { options.success({code:'verified-by-wechat'}); },
    request: async (url) => {
      if (url === '/auth/wechat') return {token:'wechat-session'};
      if (url === '/auth/qr/create') return {request_id:'q'.repeat(24),poll_token:'private-poll-secret',expires_in:180,image_url:'/mini-api/qr.png'};
      if (url === '/auth/qr/poll') return {state:'pending'};
      if (url.endsWith('/preview')) return {state:'pending',device:'Windows 设备'};
      if (url === '/me') return {nickname:'当前用户'};
      return {message:'已确认登录。'};
    },
  };
  const api = {mode, privacy:async()=>{}, token:()=>token, saveToken:value=>{token=value;},media:p=>'https://guide.example'+p,
    request:(url,options)=>{calls.push({url,options});return f.request(url,options);}};
  vm.runInNewContext(source, {
    require:()=>api, Page:value=>{definition=value;}, Date, Promise,
    wx:{login:options=>{f.loginCalls++;f.login(options);},navigateBack:()=>{f.navigations++;},switchTab:()=>{f.navigations++;},navigateTo:()=>{}},
    setInterval:fn=>{timers.set(++timerId,fn);return timerId;},clearInterval:id=>timers.delete(id),
  });
  f.page = {...definition, data:structuredClone(definition.data),setData(value){Object.assign(this.data,value);}};
  f.api = api;
  return f;
}
(async()=>{
  let f = fixture();
  await f.page.wechatLogin();
  assert.match(f.page.data.error,/隐私/);
  assert.equal(f.loginCalls,0);
  f=fixture('demo'); f.page.data.accepted=true;
  await f.page.wechatLogin(); await f.page.showQr();
  assert.match(f.page.data.error,/真实服务/);
  assert.equal(f.calls.length,0);

  f=fixture();f.page.data.accepted=true;
  f.page.data.identifier='unused';f.page.data.password='do-not-send';
  await f.page.wechatLogin();
  assert.equal(f.api.token(),'wechat-session');assert.equal(f.navigations,1);
  assert.equal(f.calls[0].options.data.code,'verified-by-wechat');
  assert.equal(f.calls[0].options.data.password,undefined);
  assert.equal(f.page.data.password,'');assert.equal(f.page.data.busy,false);

  f=fixture();f.page.data.accepted=true;f.page.data.bindExisting=true;
  await f.page.wechatLogin();assert.equal(f.loginCalls,0);
  f.page.data.identifier='existing';f.page.data.password='existing-password';
  await f.page.wechatLogin();
  assert.equal(f.calls[0].options.data.identifier,'existing');
  assert.equal(f.calls[0].options.data.password,'existing-password');

  f=fixture();f.page.data.accepted=true;f.login=options=>options.fail();
  await f.page.wechatLogin();assert.equal(f.page.data.busy,false);assert.equal(f.navigations,0);
  assert.equal(f.calls.length,0);

  f=fixture();f.page.data.accepted=true;
  f.page.onLoad({scene:encodeURIComponent('q='+'q'.repeat(24))});
  await f.page.wechatLogin();
  assert.equal(f.page.data.scanReady,true);assert.equal(f.page.data.scanAccount,'当前用户');
  assert.equal(f.navigations,0);
  assert.ok(!f.calls.some(call=>call.url.endsWith('/approve')));
  await f.page.approveScan({currentTarget:{dataset:{approved:'yes'}}});
  assert.equal(f.calls.at(-1).options.data.approved,true);
  assert.equal(f.page.data.scanDone,true);
  const callCount=f.calls.length;
  await f.page.approveScan({currentTarget:{dataset:{approved:'yes'}}});
  assert.equal(f.calls.length,callCount);
  f=fixture();f.page.data.scanRequest='q'.repeat(24);f.page.data.scanReady=true;
  await f.page.approveScan({currentTarget:{dataset:{approved:'no'}}});
  assert.equal(f.calls.at(-1).options.data.approved,false);

  f=fixture();f.page.data.accepted=true;
  await f.page.showQr();await flush();
  assert.equal(f.page.data.qrState,'pending');assert.equal(f.timers.size,1);
  assert.ok(!JSON.stringify(f.page.data).includes('private-poll-secret'));
  assert.equal(f.api.token(),'');
  f.page.onHide();assert.equal(f.timers.size,0);
  const beforeHide=f.calls.length;
  await f.page.pollQr();assert.equal(f.calls.length,beforeHide);
  f.page.onShow();await flush();assert.equal(f.timers.size,1);
  f.request=async()=>({state:'confirmed',token:'qr-session'});
  await f.page.pollQr();
  assert.equal(f.api.token(),'qr-session');assert.equal(f.navigations,1);assert.equal(f.timers.size,0);

  f=fixture();f.page.data.accepted=true;
  await f.page.showQr();await flush();
  f.page.qrExpires=0;
  await f.page.pollQr();assert.equal(f.page.data.qrState,'expired');assert.equal(f.timers.size,0);
  f.page.cancelQr();assert.equal(f.page.data.qrVisible,false);assert.equal(f.api.token(),'');

  f=fixture();f.page.data.accepted=true;
  let resolveCreate;
  f.request=url=>url==='/auth/qr/create'?new Promise(resolve=>{resolveCreate=resolve;}):Promise.resolve({});
  const creating=f.page.showQr();
  f.page.onUnload();
  resolveCreate({request_id:'q'.repeat(24),poll_token:'private-poll-secret',expires_in:180,image_url:'/image'});
  await creating;
  assert.equal(f.page.qrRequest,null);assert.equal(f.timers.size,0);assert.equal(f.navigations,0);
  assert.ok(f.calls.some(call=>call.url==='/auth/qr/cancel'));

  f=fixture();f.page.data.accepted=true;
  let finishWechat;
  f.login=options=>{finishWechat=()=>options.success({code:'late-code'});};
  const logging=f.page.wechatLogin();await flush();
  f.page.onUnload();finishWechat();await logging;
  assert.equal(f.calls.length,0);assert.equal(f.api.token(),'');

  console.log('PASS: WeChat consent, demo isolation, identity/binding payloads, explicit QR approval, private polling, expiry, hide/unload cleanup and late-response cancellation.');
})().catch(error=>{console.error(error);process.exitCode=1;});
