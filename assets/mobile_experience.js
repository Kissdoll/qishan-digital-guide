  // Runs inside Gradio's Blocks initializer. Coordinates live only in this page/session.
  (() => {
    let lastPosition = null, lastError = '', pending = false, lastFrame = null;
    let generation = 0, active = false, centerRequested = false;
    function publish(value) {
      const input = document.querySelector('#visitor-location-signal textarea, #visitor-location-signal input');
      if (input) {
        const proto = input.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
        Object.getOwnPropertyDescriptor(proto, 'value').set.call(input, JSON.stringify(value));
        input.dispatchEvent(new Event('input', {bubbles: true}));
      }
    }
    function mapWindow() {
      const frame = document.querySelector('#scenic-map-frame iframe');
      return frame && frame.contentWindow;
    }
    function showOnMap(center) {
      try {
        const win = mapWindow();
        if (win && typeof win.setUserLocation === 'function' && lastPosition) {
          if (win.setUserLocation(lastPosition, center) !== false) lastFrame = win;
        }
      } catch (_) { /* The iframe may be rebuilding. The watcher retries. */ }
    }
    function failure(message) {
      pending = false;
      centerRequested = false;
      lastError = message;
      lastPosition = null;
      try { const win = mapWindow(); if (win && win.clearUserLocation) win.clearUserLocation(); } catch (_) {}
      publish({error: message});
      try { const win = mapWindow(); if (win && win.showBanner) win.showBanner(message, false); } catch (_) {}
    }
    function requestLocation(manual = false, center = false) {
      active = true;
      if (center) centerRequested = true;
      if (pending) return;
      if (!manual && lastPosition && Date.now() - lastPosition.timestamp < 30000) {
        publish(lastPosition); showOnMap(centerRequested); centerRequested = false; return;
      }
      if (!manual && lastError) { publish({error:lastError}); return; }
      if (!window.isSecureContext) {
        failure('定位需要 HTTPS 安全连接。手机通过局域网 HTTP 地址访问时无法定位；请使用 HTTPS，或项目提供的 USB localhost 访问方式。仍可手动选择景点。'); return;
      }
      if (!navigator.geolocation) { failure('此浏览器不支持定位，请手动选择景点。'); return; }
      pending = true;
      publish({error:'正在获取实际位置，请在浏览器提示中允许定位…'});
      const token = generation;
      navigator.geolocation.getCurrentPosition(position => {
        if (token !== generation) return;
        pending = false; lastError = '';
        lastPosition = {latitude:position.coords.latitude, longitude:position.coords.longitude,
                        accuracy:position.coords.accuracy, timestamp:Date.now()};
        publish(lastPosition); showOnMap(centerRequested); centerRequested = false;
      }, error => {
        if (token !== generation) return;
        const message = error.code === 1 ? '未获得定位权限。请在浏览器的网站权限中允许定位后重试，或手动选择景点。'
          : error.code === 3 ? '定位超时，请到信号较好的位置重试，或手动选择景点。'
          : '暂时无法获取位置，请检查手机定位服务后重试，或手动选择景点。';
        failure(message);
      }, {enableHighAccuracy:true, timeout:12000, maximumAge:30000});
    }
    window.guideLocation = {request:requestLocation, cancelCenter:() => { centerRequested = false; }};
    document.addEventListener('click', event => {
      const button = event.target.closest('button');
      if (!button) return;
      if (button.hasAttribute('data-guide-location')) requestLocation(true, false);
      if (button.getAttribute('role') === 'tab') {
        const title = button.textContent.trim();
        if (title === '游览偏好' || title === '景区地图') requestLocation(false, false);
      }
      if (button.textContent.trim() === '退出登录') {
        generation++; pending = false; lastPosition = null; lastError = ''; active = false; centerRequested = false;
        publish({});
        try { const win = mapWindow(); if (win && win.clearUserLocation) win.clearUserLocation(); } catch (_) {}
      }
    });
    setInterval(() => {
      if (!active || !lastPosition) return;
      try { if (mapWindow() !== lastFrame) showOnMap(false); } catch (_) {}
    }, 1000);

    // Keep Gradio's native upload/change handler; only choose the input's capture mode.
    let picker = null, uploadInput = null, allowNativePicker = false, returnFocus = null;
    function closePicker() {
      if (picker) picker.remove();
      picker = null;
      if (returnFocus && returnFocus.focus) returnFocus.focus();
    }
    function choosePhoto(camera) {
      const input = uploadInput;
      closePicker();
      if (!input || !input.isConnected) return;
      input.accept = 'image/*';
      input.multiple = !camera;
      if (camera) input.setAttribute('capture', 'environment');
      else input.removeAttribute('capture');
      allowNativePicker = true;
      try { input.click(); } finally { allowNativePicker = false; }
    }
    document.addEventListener('click', event => {
      if (allowNativePicker || !window.matchMedia('(max-width: 900px), (pointer: coarse)').matches) return;
      const input = event.target;
      if (!input.matches || !input.matches('.chat-upload input[type="file"]')) return;
      event.preventDefault(); event.stopImmediatePropagation();
      uploadInput = input; returnFocus = document.activeElement;
      closePicker();
      picker = document.createElement('div');
      picker.className = 'photo-source-backdrop';
      picker.innerHTML = '<div class="photo-source-sheet" role="dialog" aria-modal="true" aria-label="选择图片来源">'
        + '<h3>选择图片来源</h3><button type="button" data-source="album">从相册导入</button>'
        + '<button type="button" data-source="camera">拍照</button><button type="button" data-source="cancel">取消</button></div>';
      document.body.appendChild(picker);
      picker.addEventListener('click', e => {
        const source = e.target.closest('[data-source]');
        if (source && source.dataset.source !== 'cancel') choosePhoto(source.dataset.source === 'camera');
        else if (source || e.target === picker) closePicker();
      });
      picker.querySelector('button').focus();
    }, true);
    document.addEventListener('keydown', e => {
      if (!picker) return;
      if (e.key === 'Escape') { e.preventDefault(); closePicker(); }
      if (e.key === 'Tab') {
        const buttons = Array.from(picker.querySelectorAll('button'));
        const index = buttons.indexOf(document.activeElement);
        e.preventDefault(); buttons[(index + (e.shiftKey ? 2 : 1)) % buttons.length].focus();
      }
    });
  })();
