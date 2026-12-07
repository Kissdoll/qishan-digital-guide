// 开发人员模拟器不发请求、不使用真实定位、不写入浏览器持久存储。
(() => {
  if (window.volunteerSandboxReady) return;
  window.volunteerSandboxReady = true;
  const states = new WeakMap();
  const escape = value => String(value).replace(/[&<>"']/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
  const duration = milliseconds => {
    const seconds = Math.max(0, Math.floor(milliseconds / 1000));
    const pad = value => String(value).padStart(2, '0');
    return pad(Math.floor(seconds / 3600))+':'+pad(Math.floor(seconds / 60)%60)+':'+pad(seconds%60);
  };
  function state(root) {
    let value = states.get(root);
    if (!value || value.key !== root.dataset.sandboxSession) {
      value = {key:root.dataset.sandboxSession, active:null, history:[], messages:[], images:{staff:[],volunteer:[]}};
      states.set(root, value);
    }
    return value;
  }
  const position = '<p class="vol-position">📍 模拟签到位置 · 纬度 26.032733，经度 119.204560 · 定位精度约 10 米</p>'
    + '<figure class="vol-map"><svg viewBox="0 0 700 180" role="img" aria-label="模拟签到位置示意图"><rect width="700" height="180" rx="14" fill="#f5f7fc"/><path d="M0 100H700M350 0V180" stroke="#dce2ed" stroke-width="12"/><circle cx="350" cy="100" r="10" fill="#7863c8"/><text x="370" y="92" fill="#524277">模拟签到位置</text></svg></figure>';
  function draw(root) {
    const value = state(root);
    const active = value.active;
    const clock = active ? '<strong class="vol-clock" data-volunteer-clock data-seconds="'+Math.floor((Date.now()-active.start)/1000)+'">'+duration(Date.now()-active.start)+'</strong>' : '';
    root.querySelector('[data-sim-status]').innerHTML = '<article class="vol-status"><h3>'+(active?'志愿服务进行中':'尚未签到')+'</h3>'
      + (active ? '<p>签到时间：'+escape(active.label)+'</p>'+clock+position : '<p>点击模拟签到后开始计时，左侧景区工作者页面会同步更新。</p>')+'</article>';
    root.querySelector('[data-sim-duty]').innerHTML = '<h3>在岗志愿者 · '+(active?1:0)+' 人</h3>'
      + (active?'<article class="vol-duty"><header><b>模拟志愿者</b>'+clock+'</header>'+position+'</article>':'<p class="vol-empty">暂无在岗志愿者。</p>');
    root.querySelector('[data-sim-action="checkin"]').disabled = !!active;
    root.querySelector('[data-sim-action="checkout"]').disabled = !active;
    for (const role of ['staff','volunteer']) {
      root.querySelector('[data-sim-messages="'+role+'"]').innerHTML = value.messages.length ? value.messages.map(row =>
        '<article class="vol-message '+(role===row.role?'own':'')+'"><header><b>'+(row.role==='staff'?'模拟景区工作人员':'模拟志愿者')
        +'</b><small>'+escape(row.time)+'</small></header><p>'+escape(row.text)+'</p>'
        +(row.images||[]).map(uri=>'<img class="vol-message-image" src="'+escape(uri)+'" alt="模拟消息图片" />').join('')+'</article>').join('') : '<p class="vol-empty">暂无消息，可在两个模拟角色间收发消息。</p>';
      root.querySelector('[data-sim-preview="'+role+'"]').innerHTML = value.images[role].map((uri,index)=>
        '<span><img src="'+escape(uri)+'" alt="待发送图片"/><button type="button" data-sim-remove="'+role+'" data-image-index="'+index+'" aria-label="移除图片">×</button></span>').join('');
    }
    updateComposers(root);
    root.querySelector('[data-sim-history]').innerHTML = '<h3>模拟志愿记录</h3>' + (value.history.map(row =>
      '<article class="vol-duty"><p>签到：'+escape(row.label)+'</p><p>签退：'+escape(row.end)+'</p><p>服务时长：'+duration(row.elapsed)+'</p></article>').join('') || '<p class="vol-empty">暂无已完成的模拟服务。</p>');
    const attendance = [...(active?[{...active,end:'尚未签退',elapsed:Date.now()-active.start,active:true}]:[]),...value.history.slice().reverse()];
    root.querySelector('[data-sim-staff-history]').innerHTML = '<h3>签到签退记录 · '+attendance.length+' 条</h3>'
      + (attendance.length ? '<div class="vol-attendance-scroll" tabindex="0" aria-label="模拟签到签退记录"><table><thead><tr><th>志愿者</th><th>签到时间</th><th>签退时间</th><th>服务时长</th><th>状态</th></tr></thead><tbody>'
        + attendance.map(row=>'<tr><td>模拟志愿者</td><td>'+escape(row.label)+'</td><td>'+escape(row.end)+'</td><td>'
        +(row.active?clock:duration(row.elapsed))+'</td><td>'+(row.active?'服务中':'已签退')+'</td></tr>').join('')+'</tbody></table></div>'
        : '<p class="vol-empty">暂无签到签退记录。</p>');
  }
  function updateComposers(root) {
    root.querySelectorAll('[data-sim-composer]').forEach(row=>{
      const hasText = !!row.querySelector('textarea').value.trim();
      row.classList.toggle('has-text',hasText);
      row.querySelector('[data-sim-send]').disabled = !hasText;
    });
  }
  document.addEventListener('input',event=>{
    const root = event.target.closest?.('#volunteer-developer-sandbox');
    if(root && event.target.matches('[data-sim-draft]')) updateComposers(root);
  });
  document.addEventListener('change',async event=>{
    const input = event.target;
    const role = input.dataset?.simImages;
    const root = input.closest?.('#volunteer-developer-sandbox');
    if(!root || !role) return;
    const value=state(root), files=Array.from(input.files||[]), notice=root.querySelector('[data-sim-notice]');
    input.value='';
    if(value.images[role].length+files.length>4 || files.some(file=>file.size>8*1024*1024 || !/^image\/(png|jpeg|webp|gif)$/.test(file.type))){
      notice.textContent='最多附带 4 张图片，每张不超过 8 MB。';return;
    }
    const images = await Promise.all(files.map(file=>new Promise((resolve,reject)=>{
      const reader=new FileReader();reader.onload=()=>resolve(reader.result);reader.onerror=reject;reader.readAsDataURL(file);
    }))).catch(()=>null);
    if(!images){notice.textContent='图片读取失败，请重试。';return;}
    if(!root.isConnected || state(root)!==value)return;
    if(value.images[role].length+images.length>4){notice.textContent='每条消息最多附带 4 张图片。';return;}
    value.images[role].push(...images);draw(root);
  });
  function init() {
    document.querySelectorAll('#volunteer-developer-sandbox').forEach(root => {
      if (states.get(root)?.key !== root.dataset.sandboxSession) draw(root);
    });
  }
  document.addEventListener('click', event => {
    const root = event.target.closest?.('#volunteer-developer-sandbox');
    const button = event.target.closest?.('button');
    if (!root || !button || button.disabled) return;
    const value = state(root);
    const notice = root.querySelector('[data-sim-notice]');
    if (button.dataset.simVoice) {
      const input=root.querySelector('[data-sim-draft="'+button.dataset.simVoice+'"]');
      input.value=(input.value+' 这是一条模拟语音输入。').trim();
      notice.textContent='已填入模拟识别文字，可编辑后发送；模拟语音不调用后台服务。';
      updateComposers(root);
      return;
    }
    if (button.dataset.simAction === 'reset') {
      states.delete(root);
      root.querySelectorAll('[data-sim-draft]').forEach(input => input.value = '');
      notice.textContent = '模拟体验已重置。';
    } else if (button.dataset.simRemove) {
      value.images[button.dataset.simRemove].splice(Number(button.dataset.imageIndex),1);
    } else if (button.dataset.simAction === 'checkin' && !value.active) {
      value.active = {start:Date.now(), label:new Date().toLocaleString('zh-CN', {timeZone:'Asia/Shanghai'})};
      notice.textContent = '模拟签到成功，景区工作者页面已同步。';
    } else if (button.dataset.simAction === 'checkout' && value.active) {
      value.history.push({...value.active, end:new Date().toLocaleString('zh-CN', {timeZone:'Asia/Shanghai'}), elapsed:Date.now()-value.active.start});
      value.active = null;
      notice.textContent = '模拟签退成功，模拟记录仅保存在本页面。';
    } else if (button.dataset.simSend) {
      const input = root.querySelector('[data-sim-draft="'+button.dataset.simSend+'"]');
      const text = input.value.trim();
      if (!text || text.length > 2000) { notice.textContent = '消息请输入 1～2000 字。'; return; }
      value.messages.push({role:button.dataset.simSend,text,images:[...value.images[button.dataset.simSend]],time:new Date().toLocaleString('zh-CN', {timeZone:'Asia/Shanghai'})});
      value.images[button.dataset.simSend]=[];
      input.value = '';
      notice.textContent = '模拟消息已同步到另一角色页面。';
    } else return;
    draw(root);
  });
  new MutationObserver(init).observe(document.documentElement, {childList:true, subtree:true});
  init();
})();
