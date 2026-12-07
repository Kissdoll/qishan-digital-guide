// Fullscreen the existing iframe: keep its route, location, zoom and map mode.
(() => {
  if (window.guideMapFullscreen) return;
  const style=document.createElement('style');
  style.id='guide-map-fullscreen-style';style.textContent=mapFullscreenCss;
  document.head.appendChild(style);
  let active=false, frame=null, root=null, scroll=null;
  const notify=enabled=>{
    try{frame?.contentWindow?.setMapFullscreenState?.(enabled);}catch(error){}
  };
  function finish(){
    if(!active)return;
    active=false;notify(false);root?.classList.remove('is-map-fullscreen');
    document.documentElement.classList.remove('guide-map-fullscreen-open');
    document.body.classList.remove('guide-map-fullscreen-open');
    frame=null;root=null;
    window.dispatchEvent(new Event('resize'));
    if(scroll)window.scrollTo(scroll.x,scroll.y);
    scroll=null;
  }
  async function exit(){
    try{if(frame&&document.fullscreenElement===frame)await document.exitFullscreen();}
    finally{finish();}
  }
  async function toggle(){
    if(active){await exit();return;}
    root=document.getElementById('scenic-map-frame');frame=root?.querySelector('iframe');
    if(!frame)return;
    scroll={x:window.scrollX,y:window.scrollY};active=true;
    root.classList.add('is-map-fullscreen');
    document.documentElement.classList.add('guide-map-fullscreen-open');
    document.body.classList.add('guide-map-fullscreen-open');notify(true);
    // iPhone/embedded browsers may not support element fullscreen. The fixed
    // viewport layout above remains usable, including its in-map exit button.
    try{if(typeof frame.requestFullscreen==='function')await frame.requestFullscreen();}catch(error){}
  }
  window.guideMapFullscreen={toggle,exit,isActive:()=>active};
  document.addEventListener('fullscreenchange',()=>{
    if(active&&document.fullscreenElement!==frame)finish();
  });
  document.addEventListener('keydown',event=>{if(active&&event.key==='Escape'){event.preventDefault();exit();}});
  document.addEventListener('click',event=>{
    if(!active)return;
    const tab=event.target.closest?.('button[role="tab"]');
    if(tab&&tab.id!=='scenic-map-tab-button')exit();
    if(event.target.closest?.('#personal-home-btn'))exit();
  },true);
  // A service-area switch can replace the iframe. Do not leave a fullscreen
  // shell or a scroll lock behind when that happens.
  new MutationObserver(()=>{
    if(active&&(!frame?.isConnected||root?.querySelector('iframe')!==frame||
       (typeof frame.getClientRects==='function'&&!frame.getClientRects().length)))exit();
  }).observe(document.body,{childList:true,subtree:true,attributes:true,attributeFilter:['class','style']});
})();
