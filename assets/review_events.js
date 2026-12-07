// 新公开评论、回复及评价更新时取数，静置页面不轮询。
(() => {
  if(window.reviewEventsReady)return;
  window.reviewEventsReady=true;
  let socket=null,token='',retry=null,delay=1000,sequence=0,blocked='';
  function status(text){
    const node=document.getElementById('review-live-status');
    if(node&&node.textContent!==text)node.textContent=text;
  }
  function refresh(){
    const input=document.querySelector('#review-activity-signal textarea, #review-activity-signal input');
    if(!input)return;
    const focused=document.activeElement;
    // 卡片控件会按评论 ID 复用；先结束旧卡片的焦点，避免继续输入到另一条评论。
    if(focused?.closest?.('#visitor-feedback-tab .feedback-thread')&&focused.matches('textarea,input'))focused.blur();
    const proto=input.tagName==='TEXTAREA'?HTMLTextAreaElement.prototype:HTMLInputElement.prototype;
    Object.getOwnPropertyDescriptor(proto,'value').set.call(input,String(++sequence));
    input.dispatchEvent(new Event('input',{bubbles:true}));
  }
  function stop(){
    if(retry)clearTimeout(retry);
    retry=null;
    const previous=socket;socket=null;
    if(previous){previous.onclose=null;previous.close();}
  }
  function connect(){
    if(!token||socket||retry||blocked===token)return;
    const url=new URL('guide-reviews/events',window.location.href);
    url.protocol=window.location.protocol==='https:'?'wss:':'ws:';
    const active=socket=new WebSocket(url);
    status('正在连接评论同步…');
    active.onopen=()=>active.send(JSON.stringify({token}));
    active.onmessage=event=>{
      if(socket!==active)return;
      try{
        const message=JSON.parse(event.data);
        if(message.type==='ready'||message.type==='activity'){
          delay=1000;status('');refresh();
        }
      }catch(_){/* 无效通知不触发查询。 */}
    };
    active.onclose=event=>{
      if(socket!==active)return;
      socket=null;
      if(event.code===4401||event.code===4403){blocked=token;status('评论同步授权已失效，请重新登录。');return;}
      status('评论同步连接中断，正在重新连接…');
      retry=setTimeout(()=>{retry=null;sync();},delay);delay=Math.min(delay*2,30000);
    };
  }
  function sync(){
    const panel=document.getElementById('visitor-feedback-tab');
    const next=panel?.getClientRects().length?document.querySelector('[data-review-live-token]')?.dataset.reviewLiveToken||'':'';
    if(next!==token){stop();token=next;delay=1000;}
    if(token)connect();
  }
  new MutationObserver(sync).observe(document.documentElement,{childList:true,subtree:true,attributes:true,attributeFilter:['class','style']});
  window.addEventListener('pagehide',stop);window.addEventListener('pageshow',sync);sync();
})();
