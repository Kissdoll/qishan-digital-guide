(() => {
 if(window.guideScenicCenterReady)return;
 window.guideScenicCenterReady=true;
 const backdrop=document.createElement('div');backdrop.id='scenic-site-marker-backdrop';
 backdrop.setAttribute('aria-hidden','true');document.body.append(backdrop);
 let wasOpen=false,opener=null,scheduled=false;
 const visible=node=>!!node && node.getClientRects().length>0 && getComputedStyle(node).display!=='none';
 const close=()=>document.getElementById('scenic-site-marker-close')?.click();
 function sync(){
  scheduled=false;
  const dialog=document.getElementById('scenic-site-marker-dialog');
  const open=visible(dialog);
  if(open===wasOpen)return;
  wasOpen=open;backdrop.classList.toggle('is-open',open);
  document.body.classList.toggle('guide-scenic-marker-open',open);
  if(open){
   opener=document.activeElement;
   dialog.setAttribute('role','dialog');dialog.setAttribute('aria-modal','true');
   dialog.setAttribute('aria-label','开发人员手动标点');
   document.getElementById('scenic-site-marker-close')?.focus();
   // Reopening the dialog must focus the selected/saved point, not a previous
   // national overview. The iframe also preserves any unsaved click draft.
   const frame=dialog.querySelector('#scenic-site-marker iframe');
   try{frame?.contentWindow?.focusSelectedPoint?.();}catch(error){}
  }else if(opener?.isConnected){opener.focus();opener=null;}
 }
 function schedule(){if(!scheduled){scheduled=true;requestAnimationFrame(sync);}}
 backdrop.addEventListener('click',close);
 document.addEventListener('keydown',event=>{
  if(!wasOpen)return;
  if(event.key==='Escape'){event.preventDefault();close();}
  if(event.key==='Tab'){
   const controls=Array.from(document.querySelectorAll('#scenic-site-marker-dialog button,#scenic-site-marker-dialog iframe'))
    .filter(node=>visible(node)&&!node.disabled);
   const first=controls[0],last=controls[controls.length-1];
   if(event.shiftKey&&document.activeElement===first){event.preventDefault();last?.focus();}
   else if(!event.shiftKey&&document.activeElement===last){event.preventDefault();first?.focus();}
  }
 });
 new MutationObserver(schedule).observe(document.body,{childList:true,subtree:true,attributes:true,attributeFilter:['class','style']});
 sync();
})();
