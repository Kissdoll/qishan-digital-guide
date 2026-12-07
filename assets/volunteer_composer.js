// 输入状态只控制消息条，不触发服务端刷新；空白文字不能发送。
(() => {
  if(window.volunteerComposerReady)return;
  window.volunteerComposerReady=true;
  function sync(){
    const row=document.getElementById('volunteer-composer');
    const text=row?.querySelector('#volunteer-draft textarea');
    if(!row||!text)return;
    const hasText=!!text.value.trim();
    if(row.classList.contains('has-text')!==hasText)row.classList.toggle('has-text',hasText);
    const recording=Array.from(row.querySelectorAll('#volunteer-voice button.stop-button, #volunteer-voice button.stop-button-paused'))
      .some(button=>getComputedStyle(button).display!=='none');
    if(row.classList.contains('is-recording')!==recording)row.classList.toggle('is-recording',recording);
    const send=row.querySelector('#volunteer-send');
    if(send)send.disabled=!hasText||recording;
  }
  document.addEventListener('input',event=>{
    if(event.target.closest?.('#volunteer-draft'))sync();
  });
  document.addEventListener('keydown',event=>{
    if(event.target.closest?.('#volunteer-draft') && event.key==='Enter' && !event.shiftKey && !event.target.value.trim()){
      event.preventDefault();event.stopImmediatePropagation();
    }
  },true);
  new MutationObserver(sync).observe(document.documentElement,{childList:true,subtree:true,attributes:true,attributeFilter:['class','style']});
  sync();
})();
