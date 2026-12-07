/**
 * 无依赖截图器：直接用 Edge 的 DevTools 协议（CDP）截图。
 *
 * 为什么要自己写：这台开发机上 **没有** playwright / puppeteer
 * （sadtalker 环境和 base 环境都没有，`npm ls -g` 也只有 claude-code），
 * 但改 CSS 版式的活儿**只能靠真渲染验证** —— 计算后的样式是浏览器算的，
 * 静态读 CSS 判断不了「绝对定位有没有生效」「框宽是 100% 还是 auto」这类问题。
 * Edge 是本机默认浏览器，CDP 是它自带的；Node 22+ 有全局 WebSocket，
 * 于是不需要装任何东西就能驱动它。
 *
 * 用法：
 *   node tools/screenshot_edge.cjs --url http://127.0.0.1:7863 --out shot.png \
 *        [--width 1440] [--height 900] [--eval "document.getElementById('lc-tab-reg').click()"] \
 *        [--wait 1200]
 *
 * --eval 在页面加载完成后、截图前执行，用来点页签、切模式。执行前会再等
 * --wait 毫秒，给 gradio 的响应式更新留时间（点页签要先发请求再回填 DOM）。
 */
const fs = require('fs');
const os = require('os');
const path = require('path');
const { spawn } = require('child_process');

const EDGE = 'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe';

function arg(name, fallback) {
  const i = process.argv.indexOf('--' + name);
  return i === -1 ? fallback : process.argv[i + 1];
}
const sleep = ms => new Promise(r => setTimeout(r, ms));

async function main() {
  const url = arg('url');
  const out = arg('out', 'shot.png');
  const width = Number(arg('width', 1440));
  const height = Number(arg('height', 900));
  const prepare = arg('eval', '');
  const wait = Number(arg('wait', 1500));
  if (!url) throw new Error('缺少 --url');

  const port = 9000 + Math.floor(Math.random() * 900);
  const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'edge-shot-'));
  const edge = spawn(EDGE, [
    '--headless=new', `--remote-debugging-port=${port}`, `--user-data-dir=${profile}`,
    '--no-first-run', '--no-default-browser-check', '--disable-gpu',
    `--window-size=${width},${height}`, 'about:blank',
  ], { stdio: 'ignore' });

  const kill = () => { try { edge.kill(); } catch (_) {} };
  process.on('exit', kill);

  // 等 CDP 端口起来
  let targets = null;
  for (let i = 0; i < 60 && !targets; i++) {
    await sleep(250);
    try {
      const res = await fetch(`http://127.0.0.1:${port}/json/list`);
      const list = await res.json();
      const page = list.find(t => t.type === 'page');
      if (page) targets = page;
    } catch (_) { /* 还没起来 */ }
  }
  if (!targets) throw new Error('Edge 的 CDP 端口没起来');

  const ws = new WebSocket(targets.webSocketDebuggerUrl);
  await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });

  let seq = 0;
  const pending = new Map();
  ws.onmessage = ev => {
    const msg = JSON.parse(ev.data);
    if (msg.id && pending.has(msg.id)) {
      const { resolve, reject } = pending.get(msg.id);
      pending.delete(msg.id);
      msg.error ? reject(new Error(JSON.stringify(msg.error))) : resolve(msg.result);
    }
  };
  const send = (method, params = {}) => new Promise((resolve, reject) => {
    const id = ++seq;
    pending.set(id, { resolve, reject });
    ws.send(JSON.stringify({ id, method, params }));
  });

  await send('Page.enable');
  // Optional exact viewport for mobile layout checks; preserve legacy captures.
  if (process.argv.includes('--viewport')) {
    await send('Emulation.setDeviceMetricsOverride', {width, height, deviceScaleFactor:1, mobile:true});
  }
  const errors = [];
  ws.addEventListener('message', ev => {
    const msg = JSON.parse(ev.data);
    if (msg.method === 'Runtime.exceptionThrown') {
      errors.push(msg.params.exceptionDetails.exception?.description || '页面异常');
    }
  });
  await send('Runtime.enable');

  await send('Page.navigate', { url });
  await sleep(wait);

  // gradio 的前端 bundle 是本地服务的，冷启动要几秒，期间页面只有「加载中...」。
  // --until 是个 JS 表达式，轮询到为真才继续 —— 比猜一个等待秒数可靠。
  const until = arg('until', '');
  if (until) {
    let ok = false;
    for (let i = 0; i < 60 && !ok; i++) {
      const r = await send('Runtime.evaluate', { expression: `!!(${until})` });
      ok = r.result.value === true;
      if (!ok) await sleep(500);
    }
    if (!ok) throw new Error(`等不到条件：${until}`);
  }

  if (prepare) {
    // returnByValue：不加的话返回的是个 remote objectId，取值要再发一轮，
    // 拿到的 `value` 是 undefined —— 量尺寸那种返回对象的表达式会静默没输出。
    const result = await send('Runtime.evaluate',
      { expression: prepare, awaitPromise: true, returnByValue: true });
    if (result.exceptionDetails) {
      throw new Error('--eval 执行失败：' + JSON.stringify(result.exceptionDetails));
    }
    // 点页签会触发一次到服务端的往返，等它回填完再截。
    await sleep(Math.max(wait, 1200));
    // --eval 是个表达式时把结果打出来，方便量盒高、查计算样式，
    // 省得另开一个脚本（`.click()` 这类返回 undefined 的不会打）。
    if (result.result && result.result.value !== undefined) {
      console.log('eval →', JSON.stringify(result.result.value));
    }
  }

  const shot = await send('Page.captureScreenshot', { format: 'png' });
  fs.writeFileSync(out, Buffer.from(shot.data, 'base64'));
  console.log(`已保存 ${out} (${width}x${height})`);
  if (errors.length) console.log('页面异常：\n' + errors.join('\n'));
  ws.close();
  kill();
}

main().catch(err => { console.error('截图失败：' + err.message); process.exit(1); });
