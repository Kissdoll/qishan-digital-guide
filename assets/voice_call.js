/* Same-origin voice call UI. The model API key never reaches this document. */
(function () {
  if (window.GuideVoiceCall) return;
  const svg = function (body) {
    return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + body + '</svg>';
  };
  const phoneIcon = svg('<path d="M5 3h4l2 5-3 2a15 15 0 0 0 6 6l2-3 5 2v4a2 2 0 0 1-2 2C10 21 3 14 3 5a2 2 0 0 1 2-2Z"/>');
  const micIcon = svg('<rect x="9" y="2" width="6" height="12" rx="3"/><path d="M5 10v2a7 7 0 0 0 14 0v-2M12 19v3M8 22h8"/>');
  const mutedIcon = svg('<path d="M3 3l18 18M9 5v6a3 3 0 0 0 5 2M15 9V5a3 3 0 0 0-5-2M5 10v2a7 7 0 0 0 12 5M19 10v2M12 19v3M8 22h8"/>');
  let overlay, stage, status, caption, microphone, title;
  let active = false, muted = false, connecting = false, generation = 0;
  let ws, context, stream, capture, inputNode, silentGain, analyser, meter;
  let avatarFrame, originalAvatarFrame, savedFocus;
  let sources = new Set(), nextPlay = 0, turn = 0, voiceFrames = 0, lastInterrupt = 0;
  let heartbeat, clock, animation, syncTimer, startedAt = 0, statusText = '', byteCarry = null;

  function paintStatus(text, error) {
    statusText = text;
    status.textContent = text;
    status.classList.toggle('error', !!error);
  }
  function frameWindow() { return avatarFrame && avatarFrame.contentWindow; }
  function mouth(value) {
    try {
      const target = frameWindow();
      if (target && target.guideVoiceMouth) target.guideVoiceMouth(value);
    } catch (e) { /* The call works with a static photograph as well. */ }
  }
  function clearAudio() {
    sources.forEach(function (node) { try { node.stop(); } catch (e) {} });
    sources.clear();
    nextPlay = context ? context.currentTime : 0;
    byteCarry = null;
    mouth(0);
  }
  function transmit(value) {
    if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(value));
  }
  function syncHistory() {
    clearTimeout(syncTimer);
    syncTimer = setTimeout(function () {
      const button = document.getElementById('voice-call-sync');
      if (button) button.click();
    }, 120);
  }
  function restoreAvatar() {
    try {
      const win = originalAvatarFrame && originalAvatarFrame.contentWindow;
      if (win && win.guideVoicePauseAvatar) win.guideVoicePauseAvatar(false);
    } catch (e) {}
    avatarFrame = originalAvatarFrame = null;
    stage.querySelectorAll('iframe, img, .guide-call-placeholder').forEach(function (el) { el.remove(); });
  }
  function releaseMedia() {
    clearInterval(heartbeat);
    clearInterval(clock);
    cancelAnimationFrame(animation);
    if (stream) stream.getTracks().forEach(function (track) { track.stop(); });
    stream = null;
    if (capture) { capture.port.onmessage = null; capture.disconnect(); }
    if (inputNode) inputNode.disconnect();
    if (silentGain) silentGain.disconnect();
    capture = inputNode = silentGain = null;
    clearAudio();
    if (context) context.close().catch(function () {});
    context = null;
  }
  function finish(hide) {
    generation++;
    connecting = false;
    transmit({type:'end'});
    if (ws) { ws.onclose = null; ws.close(); ws = null; }
    releaseMedia();
    syncHistory();
    if (hide) {
      active = false;
      restoreAvatar();
      overlay.hidden = true;
      document.body.classList.remove('guide-call-active');
      if (savedFocus && savedFocus.isConnected) savedFocus.focus();
    }
  }
  function fail(text) {
    if (!active) return;
    finish(false);
    paintStatus(text, true);
  }
  function mount() {
    if (overlay) return;
    overlay = document.createElement('section');
    overlay.className = 'guide-call-overlay';
    overlay.hidden = true;
    overlay.setAttribute('role', 'dialog');
    overlay.setAttribute('aria-modal', 'true');
    overlay.setAttribute('aria-labelledby', 'guide-call-title');
    overlay.innerHTML = '<header class="guide-call-heading"><h2 id="guide-call-title">数字人语音通话</h2>' +
      '<p class="guide-call-status" role="status" aria-live="polite"></p></header>' +
      '<div class="guide-call-stage"><p class="guide-call-caption" aria-live="polite"></p></div>' +
      '<div class="guide-call-actions"><button type="button" class="guide-call-microphone" aria-label="关闭麦克风" title="关闭麦克风" aria-pressed="true">' + micIcon + '</button>' +
      '<button type="button" class="guide-call-end" aria-label="结束通话" title="结束通话">' + svg('<path d="M6 6l12 12M18 6L6 18"/>') + '</button></div>';
    document.body.appendChild(overlay);
    stage = overlay.querySelector('.guide-call-stage');
    status = overlay.querySelector('.guide-call-status');
    caption = overlay.querySelector('.guide-call-caption');
    title = overlay.querySelector('h2');
    microphone = overlay.querySelector('.guide-call-microphone');
    microphone.addEventListener('click', function () {
      muted = !muted;
      voiceFrames = 0;
      if (stream) stream.getAudioTracks().forEach(function (track) { track.enabled = !muted; });
      microphone.classList.toggle('muted', muted);
      microphone.innerHTML = muted ? mutedIcon : micIcon;
      microphone.setAttribute('aria-pressed', String(!muted));
      const label = muted ? '开启麦克风' : '关闭麦克风';
      microphone.setAttribute('aria-label', label);
      microphone.title = label;
      transmit({type:'mute', muted:muted});
      if (context) paintStatus(muted ? '麦克风已关闭' : '正在聆听');
    });
    overlay.querySelector('.guide-call-end').addEventListener('click', function () { finish(true); });
    overlay.addEventListener('keydown', function (event) {
      if (event.key === 'Escape') { event.preventDefault(); finish(true); }
      if (event.key === 'Tab') {
        const end = overlay.querySelector('.guide-call-end');
        if (event.shiftKey && document.activeElement === microphone) { event.preventDefault(); end.focus(); }
        else if (!event.shiftKey && document.activeElement === end) { event.preventDefault(); microphone.focus(); }
      }
    });
  }
  function enlargeAvatar() {
    originalAvatarFrame = document.querySelector('.live2d-wrap iframe');
    if (originalAvatarFrame && originalAvatarFrame.getBoundingClientRect().width) {
      // 移动 iframe 会重载文档并破坏普通问答的音频钩子；通话使用独立副本。
      avatarFrame = originalAvatarFrame.cloneNode(false);
      avatarFrame.setAttribute('data-voice-call', 'true');
      avatarFrame.title = '通话数字人';
      stage.insertBefore(avatarFrame, caption);
      try {
        const win = originalAvatarFrame.contentWindow;
        if (win.guideVoicePauseAvatar) win.guideVoicePauseAvatar(true);
      } catch (e) {}
    } else {
      avatarFrame = null;
      const image = document.querySelector('#guide-photo-stage img');
      if (image) stage.insertBefore(image.cloneNode(true), caption);
      else {
        const placeholder = document.createElement('div');
        placeholder.className = 'guide-call-placeholder';
        placeholder.textContent = '数字人正在连接';
        stage.insertBefore(placeholder, caption);
      }
    }
  }
  async function prepareMicrophone(myGeneration) {
    if (!window.isSecureContext || !navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      throw new Error('麦克风需要 HTTPS 或本机 localhost 环境，请结束通话后检查访问地址。');
    }
    const devices = await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:true, noiseSuppression:true, autoGainControl:true, channelCount:1}});
    if (!active || generation !== myGeneration) { devices.getTracks().forEach(function (track) { track.stop(); }); return; }
    stream = devices;
    stream.getAudioTracks().forEach(function (track) { track.enabled = !muted; });
    const response = await fetch('/file=assets/voice_worklet.js');
    if (!response.ok) throw new Error('通话音频组件未能加载，请刷新页面后重试。');
    const moduleUrl = URL.createObjectURL(new Blob([await response.text()], {type:'application/javascript'}));
    try { await context.audioWorklet.addModule(moduleUrl); }
    finally { URL.revokeObjectURL(moduleUrl); }
    if (!active || generation !== myGeneration || !context) return;
    inputNode = context.createMediaStreamSource(stream);
    capture = new AudioWorkletNode(context, 'guide-voice-capture');
    silentGain = context.createGain();
    silentGain.gain.value = 0;
    inputNode.connect(capture);
    capture.connect(silentGain);
    silentGain.connect(context.destination);
    capture.port.onmessage = function (event) {
      if (!active || muted || !ws || ws.readyState !== WebSocket.OPEN) return;
      if (ws.bufferedAmount > 128000) { fail('网络不稳定，请结束通话后重新连接。'); return; }
      ws.send(event.data.pcm);
      if (sources.size && event.data.rms > 0.045) voiceFrames++;
      else voiceFrames = 0;
      if (voiceFrames >= 3 && performance.now() - lastInterrupt > 800) {
        lastInterrupt = performance.now();
        clearAudio();
        transmit({type:'interrupt'});
        paintStatus('正在聆听');
      }
    };
  }
  function open() {
    mount();
    if (active) return;
    active = connecting = true;
    muted = false;
    turn = voiceFrames = 0;
    const myGeneration = ++generation;
    savedFocus = document.activeElement;
    overlay.hidden = false;
    caption.textContent = '';
    title.textContent = '数字人语音通话';
    microphone.classList.remove('muted');
    microphone.innerHTML = micIcon;
    microphone.setAttribute('aria-pressed', 'true');
    microphone.setAttribute('aria-label', '关闭麦克风');
    microphone.title = '关闭麦克风';
    document.body.classList.add('guide-call-active');
    if (window.__guideMedias) window.__guideMedias.forEach(function (media) { try { media.pause(); } catch (e) {} });
    document.querySelectorAll('#guide-photo-stage video').forEach(function (media) { media.pause(); });
    enlargeAvatar();
    microphone.focus();
    paintStatus('正在连接，请允许使用麦克风');
    try {
      const Audio = window.AudioContext || window.webkitAudioContext;
      context = new Audio({sampleRate:48000});
      context.resume().catch(function () {});
      analyser = context.createAnalyser();
      analyser.fftSize = 1024;
      analyser.connect(context.destination);
      meter = new Float32Array(analyser.fftSize);
      const animate = function () {
        if (!active || !context) return;
        analyser.getFloatTimeDomainData(meter);
        let energy = 0;
        for (const sample of meter) energy += sample * sample;
        mouth(Math.sqrt(energy / meter.length));
        animation = requestAnimationFrame(animate);
      };
      animate();
      const readiness = prepareMicrophone(myGeneration);
      window.GuideVoiceCall.microphoneReady = readiness;
      readiness.catch(function (error) {
        if (active && generation === myGeneration) fail(error.name === 'NotAllowedError' ? '麦克风权限未开启，请结束通话并允许麦克风后重试。' : error.message);
      });
    } catch (error) { fail('当前浏览器无法启动通话音频，请使用 Chrome、Edge 或 Safari 重试。'); }
  }
  function playAudio(data) {
    if (!context || data.turn !== turn) return;
    const binary = atob(data.data);
    let bytes = Uint8Array.from(binary, function (char) { return char.charCodeAt(0); });
    if (byteCarry !== null) {
      const joined = new Uint8Array(bytes.length + 1);
      joined[0] = byteCarry;
      joined.set(bytes, 1);
      bytes = joined;
      byteCarry = null;
    }
    if (bytes.length % 2) { byteCarry = bytes[bytes.length - 1]; bytes = bytes.slice(0, -1); }
    if (!bytes.length) return;
    const buffer = context.createBuffer(1, bytes.length / 2, data.rate);
    const values = buffer.getChannelData(0);
    const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
    for (let i = 0; i < values.length; i++) values[i] = view.getInt16(i * 2, true) / 32768;
    const node = context.createBufferSource();
    node.buffer = buffer;
    node.connect(analyser);
    const when = Math.max(context.currentTime + 0.015, nextPlay);
    nextPlay = when + buffer.duration;
    if (nextPlay - context.currentTime > 25) { fail('语音播放缓冲过长，请结束通话后重试。'); return; }
    sources.add(node);
    node.onended = function () {
      sources.delete(node);
      node.disconnect();
      if (!sources.size && active && context) { mouth(0); paintStatus(muted ? '麦克风已关闭' : '正在聆听'); }
    };
    node.start(when);
  }
  async function authorize(ticket) {
    if (!active || !connecting) return;
    const myGeneration = generation;
    try {
      const data = JSON.parse(ticket || '{}');
      if (data.error || !data.token) throw new Error(data.error || '通话授权失败，请结束后重新拨打。');
      await window.GuideVoiceCall.microphoneReady;
      if (!active || !connecting || myGeneration !== generation) return;
      title.textContent = '与' + data.avatar.replace(/（.*$/, '') + '通话';
      const root = new URL(window.location.href);
      root.protocol = root.protocol === 'https:' ? 'wss:' : 'ws:';
      root.pathname = root.pathname.replace(/\/$/, '') + '/guide-voice/ws';
      root.search = root.hash = '';
      ws = new WebSocket(root.href);
      ws.onopen = function () { transmit({type:'authenticate', token:data.token}); };
      ws.onmessage = function (event) {
        if (!active || myGeneration !== generation) return;
        const message = JSON.parse(event.data);
        if (message.type === 'ready') {
          connecting = false;
          startedAt = Date.now();
          transmit({type:'mute', muted:muted});
          heartbeat = setInterval(function () { transmit({type:'ping'}); }, 10000);
          clock = setInterval(function () {
            const seconds = Math.floor((Date.now() - startedAt) / 1000);
            status.textContent = statusText + ' · ' + String(Math.floor(seconds / 60)).padStart(2, '0') + ':' + String(seconds % 60).padStart(2, '0');
            transmit({type:'playback', queued:context ? Math.max(0, nextPlay - context.currentTime) : 0});
          }, 500);
        } else if (message.type === 'status') paintStatus(muted ? '麦克风已关闭' : message.text);
        else if (message.type === 'hearing') caption.textContent = '您：' + message.text;
        else if (message.type === 'user') { turn = message.turn; caption.textContent = '您：' + message.text; }
        else if (message.type === 'assistant') caption.textContent = message.text;
        else if (message.type === 'audio') playAudio(message);
        else if (message.type === 'interrupted') clearAudio();
        else if (message.type === 'turn_done') syncHistory();
        else if (message.type === 'error') fail(message.text);
      };
      ws.onerror = function () { fail('无法连接语音通话服务，请结束后重新拨打。'); };
      ws.onclose = function () { if (active && context) fail('通话连接已断开，请结束后重新拨打。'); };
    } catch (error) { if (active && generation === myGeneration) fail(error.message); }
  }
  window.GuideVoiceCall = {authorize:authorize, close:function () { if (active) finish(true); }, microphoneReady:null};
  document.addEventListener('click', function (event) {
    if (!event.target.closest || !event.target.closest('#voice-call-open')) return;
    if (active) { event.preventDefault(); event.stopImmediatePropagation(); return; }
    open();
  }, true);
  function decorate() {
    const button = document.getElementById('voice-call-open');
    if (!button) return;
    button.setAttribute('aria-label', '与数字人语音通话');
    button.title = '与数字人语音通话';
    if (!button.querySelector('svg')) button.innerHTML = phoneIcon;
  }
  decorate();
  setInterval(decorate, 700);
  window.addEventListener('pagehide', function () { if (active) finish(true); });
})();
