// 无定时取数：活动通知和重新连接成功时才触发原生 Gradio 查询。
(() => {
  if (window.volunteerEventsReady) return;
  window.volunteerEventsReady = true;
  let socket = null, token = '', retry = null, delay = 1000, sequence = 0, blocked = '';
  function status(text) {
    const node = document.getElementById('volunteer-live-status');
    if (node && node.textContent !== text) node.textContent = text;
  }
  function refresh() {
    const input = document.querySelector('#volunteer-activity-signal textarea, #volunteer-activity-signal input');
    if (!input) return;
    const proto = input.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    Object.getOwnPropertyDescriptor(proto, 'value').set.call(input, String(++sequence));
    input.dispatchEvent(new Event('input', {bubbles:true}));
  }
  function stop() {
    if (retry) clearTimeout(retry);
    retry = null;
    const previous = socket;
    socket = null;
    if (previous) { previous.onclose = null; previous.close(); }
  }
  function connect() {
    if (!token || socket || retry || blocked === token) return;
    const url = new URL('guide-volunteer/events', window.location.href);
    url.protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const active = socket = new WebSocket(url);
    status('正在连接活动同步…');
    active.onopen = () => active.send(JSON.stringify({token}));
    active.onmessage = event => {
      if (socket !== active) return;
      try {
        const message = JSON.parse(event.data);
        if (message.type === 'ready' || message.type === 'activity') {
          delay = 1000;
          status('活动同步已连接 · 签到、签退及新消息即时更新');
          refresh();
        }
      } catch (_) { /* 无效通知不触发取数。 */ }
    };
    active.onclose = event => {
      if (socket !== active) return;
      socket = null;
      if (event.code === 4401 || event.code === 4403) {
        blocked = token;
        status('活动同步授权已失效，请退出后重新登录。');
        return;
      }
      status('活动同步连接中断，正在重新连接…');
      retry = setTimeout(() => { retry = null; sync(); }, delay);
      delay = Math.min(delay * 2, 30000);
    };
  }
  function sync() {
    const zone = document.getElementById('volunteer-zone');
    const next = zone?.getClientRects().length ? document.querySelector('[data-volunteer-live-token]')?.dataset.volunteerLiveToken || '' : '';
    if (next !== token) { stop(); token = next; delay = 1000; }
    if (token) connect();
  }
  new MutationObserver(sync).observe(document.documentElement, {childList:true, subtree:true, attributes:true, attributeFilter:['style','class']});
  window.addEventListener('pagehide', stop);
  window.addEventListener('pageshow', sync);
  sync();
})();
