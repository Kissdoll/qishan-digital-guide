// 原生日历，无第三方依赖。只把完整选择写入 Gradio 信号，不在浏览器筛选业务数据。
(() => {
  const PRESETS = ['今天','昨天','近7天','近30天','本月','上月','自定义'];
  const states = new WeakMap();
  let current = null;
  const parseDay = s => new Date(s + 'T00:00:00Z');
  const day = d => d.toISOString().slice(0,10);
  const shiftDay = (s,n) => {const d=parseDay(s);d.setUTCDate(d.getUTCDate()+n);return day(d);};
  const monthStart = s => s.slice(0,7)+'-01';
  const shiftMonth = (s,n) => {const d=parseDay(monthStart(s));d.setUTCMonth(d.getUTCMonth()+n);return day(d);};
  function presetRange(preset,latest) {
    if (!latest) return {preset,start:'',end:''};
    let start=latest,end=latest;
    if(preset==='昨天') start=end=shiftDay(latest,-1);
    if(preset==='近7天') start=shiftDay(latest,-6);
    if(preset==='近30天') start=shiftDay(latest,-29);
    if(preset==='本月') start=monthStart(latest);
    if(preset==='上月') {start=shiftMonth(latest,-1);end=shiftDay(monthStart(latest),-1);}
    return {preset,start,end};
  }
  function monthCells(first) {
    const start=parseDay(first), offset=(start.getUTCDay()+6)%7;
    const last=+shiftDay(shiftMonth(first,1),-1).slice(-2);
    return Array(offset).fill('').concat(Array.from({length:last},(_,i)=>first.slice(0,8)+String(i+1).padStart(2,'0')));
  }
  // Node 测试使用相同纯函数；浏览器只初始化交互，不导出内部业务状态。
  if(typeof module!=='undefined' && module.exports) module.exports={presetRange,monthCells,shiftMonth};
  if(typeof document==='undefined') return;
  function close() {
    if(!current) return;
    current.panel.remove();
    current.root.querySelector('[data-td-toggle]')?.setAttribute('aria-expanded','false');
    current=null;
  }
  function commit(state,selection) {
    const input=document.querySelector('#'+state.id+'-time-selection textarea, #'+state.id+'-time-selection input');
    if(!input) return;
    const proto=input.tagName==='TEXTAREA'?HTMLTextAreaElement.prototype:HTMLInputElement.prototype;
    Object.getOwnPropertyDescriptor(proto,'value').set.call(input,JSON.stringify(selection));
    input.dispatchEvent(new Event('input',{bubbles:true}));
    const label=selection.preset==='自定义'?selection.start+' ~ '+selection.end:selection.preset;
    state.root.querySelector('[data-td-label]').textContent=label;
    state.root.querySelector('[data-td-toggle]').setAttribute('aria-label',(state.root.dataset.title||'时间维度')+'：'+label);
    state.selection={...selection,latest:state.selection.latest};
    state.root.dataset.selection=JSON.stringify({...state.selection,label});
    close();
  }
  function draw(state) {
    const {panel,selection}=state;
    const start=state.custom?state.start:selection.start, end=state.custom?state.end:selection.end;
    const hint=state.custom?(state.start?'请选择结束日期（可与开始日期同一天）':'请选择开始日期'):'点击日期可选择自定义区间';
    const monthHTML=first=>'<section><div class="td-month-title">'+first.slice(0,4)+'年'+Number(first.slice(5,7))+'月</div><div class="td-days">'+
      ['一','二','三','四','五','六','日'].map(x=>'<span class="td-weekday">'+x+'</span>').join('')+
      monthCells(first).map(value=>{
        if(!value) return '<span></span>';
        const disabled=!!(state.custom && state.start && !state.end && value<state.start);
        const cls='td-day'+(start&&end&&value>=start&&value<=end?' in-range':'')+(value===start||value===end?' endpoint':'')+(value===selection.latest?' latest':'');
        return '<button type="button" class="'+cls+'" data-td-day="'+value+'" aria-label="'+value+'" '+(disabled?'disabled':'')+'>'+Number(value.slice(-2))+'</button>';
      }).join('')+'</div></section>';
    panel.innerHTML='<aside class="td-presets" aria-label="快捷时间范围">'+PRESETS.map(p=>'<button type="button" data-td-preset="'+p+'" class="'+((state.custom?'自定义':selection.preset)===p?'active':'')+'">'+p+'</button>').join('')+'</aside>'+
      '<div class="td-calendars"><div class="td-calendar-head"><button type="button" data-td-nav="-1" aria-label="上个月">‹</button><span class="td-hint">'+hint+'</span><button type="button" data-td-nav="1" aria-label="下个月">›</button></div><div class="td-months">'+monthHTML(state.month)+monthHTML(shiftMonth(state.month,1))+'</div><div class="td-footer">'+
      (state.start&&state.custom?state.start+(state.end?' ~ '+state.end:' ~ 请选择结束日期'):selection.start?selection.start+' ~ '+selection.end:'暂无日期数据')+
      ' · 数据最新日期：'+(selection.latest||'暂无')+'</div></div>';
  }
  function position(state) {
    const rect=state.root.querySelector('[data-td-toggle]').getBoundingClientRect();
    const panel=state.panel;
    panel.style.left=Math.max(12,Math.min(rect.left,window.innerWidth-panel.offsetWidth-12))+'px';
    panel.style.top=Math.max(12,Math.min(rect.bottom+8,window.innerHeight-panel.offsetHeight-12))+'px';
  }
  function open(root) {
    if(current?.root===root) {close();return;}
    close();
    const selection=JSON.parse(root.dataset.selection);
    const ref=selection.end||selection.latest||day(new Date()); // 空数据时仅用于浏览日历，不作为筛选锚点。
    const panel=document.createElement('div');
    panel.className='td-panel';panel.setAttribute('role','dialog');panel.setAttribute('aria-label','选择时间维度');
    const state={root,id:root.dataset.timeDimension,selection,panel,month:shiftMonth(ref,-1),custom:false,start:'',end:''};
    states.set(panel,state);current=state;
    draw(state);document.body.appendChild(panel);position(state);
    root.querySelector('[data-td-toggle]').setAttribute('aria-expanded','true');
  }
  document.addEventListener('click',event=>{
    const trigger=event.target.closest('[data-td-toggle]');
    if(trigger) {open(trigger.closest('[data-time-dimension]'));return;}
    const panel=event.target.closest('.td-panel'), state=panel&&states.get(panel);
    if(!state) {close();return;}
    const preset=event.target.closest('[data-td-preset]')?.dataset.tdPreset;
    if(preset==='自定义') {state.custom=true;state.start='';state.end='';draw(state);position(state);return;}
    if(preset) {commit(state,presetRange(preset,state.selection.latest));return;}
    const nav=event.target.closest('[data-td-nav]')?.dataset.tdNav;
    if(nav) {state.month=shiftMonth(state.month,Number(nav));draw(state);return;}
    const value=event.target.closest('[data-td-day]')?.dataset.tdDay;
    if(value && !event.target.closest('button').disabled) {
      if(!state.custom||!state.start||state.end) {state.custom=true;state.start=value;state.end='';draw(state);return;}
      if(value>=state.start) {state.end=value;commit(state,{preset:'自定义',start:state.start,end:value});}
    }
  });
  document.addEventListener('keydown',event=>{if(event.key==='Escape') {const root=current?.root;close();root?.querySelector('[data-td-toggle]')?.focus();}});
  window.addEventListener('resize',()=>{if(current) position(current);});
  window.addEventListener('scroll',event=>{if(current&&!current.panel.contains(event.target)) position(current);},true);
  new MutationObserver(()=>{if(current&&(!current.root.isConnected||current.root.getBoundingClientRect().width===0)) close();}).observe(document.documentElement,{childList:true,subtree:true,attributes:true,attributeFilter:['class','style']});
})();
