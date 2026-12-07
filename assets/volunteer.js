  // 浏览器定位仅在志愿者主动点击签到时申请；不启动持续定位。
  (() => {
    if (window.volunteerPortalReady) return;
    window.volunteerPortalReady = true;
    let pending = false;
    const clocks = new WeakMap();
    function accountId() {
      const node = document.querySelector('#volunteer-status [data-vol-account]');
      return node ? node.dataset.volAccount : '';
    }
    function message(text) {
      const node = document.getElementById('volunteer-location-message');
      if (node) node.textContent = text;
    }
    function publish(value) {
      const input = document.querySelector('#volunteer-location-signal textarea, #volunteer-location-signal input');
      if (!input) return;
      const proto = input.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
      Object.getOwnPropertyDescriptor(proto, 'value').set.call(input, JSON.stringify(value));
      input.dispatchEvent(new Event('input', {bubbles:true}));
    }
    document.addEventListener('click', event => {
      const button = event.target.closest('#volunteer-check-in');
      if (!button || button.disabled || pending) return;
      const id = accountId();
      if (!id) return;
      pending = true;
      message('正在获取当前位置，请在浏览器提示中允许定位…');
      const done = value => {
        pending = false;
        // 定位回调到达时可能已经切换账号，不让旧定位触发新账号签到。
        if (id !== accountId()) { message(''); return; }
        message(value.error || '定位已取得。');
        publish(Object.assign({}, value, {account_id:id, request_id:Date.now()}));
      };
      if (!window.isSecureContext) {
        done({error:'定位需要 HTTPS 或 localhost。请使用安全连接后重新签到。'}); return;
      }
      if (!navigator.geolocation) {
        done({error:'浏览器不支持定位，请使用支持定位的浏览器。'}); return;
      }
      navigator.geolocation.getCurrentPosition(position => {
        done({latitude:position.coords.latitude, longitude:position.coords.longitude,
              accuracy:position.coords.accuracy, timestamp:position.timestamp});
      }, error => {
        const text = error.code === 1 ? '未获得定位权限，请在浏览器网站权限中允许定位后重试。'
          : error.code === 3 ? '定位超时，请检查定位服务或移动到信号较好的位置后重试。'
          : '暂时无法取得当前位置，请开启设备定位服务后重试。';
        done({error:text});
      }, {enableHighAccuracy:true, maximumAge:0, timeout:15000});
    }, true);
    setInterval(() => {
      document.querySelectorAll('[data-volunteer-clock]').forEach(node => {
        let state = clocks.get(node);
        const base = Number(node.dataset.seconds) || 0;
        if (!state || state.base !== base) {
          state = {base:base, start:performance.now()}; clocks.set(node, state);
        }
        const seconds = Math.max(0, Math.floor(state.base + (performance.now()-state.start)/1000));
        const pad = n => String(n).padStart(2, '0');
        node.textContent = pad(Math.floor(seconds/3600)) + ':' + pad(Math.floor(seconds/60)%60) + ':' + pad(seconds%60);
      });
    }, 500);
  })();
