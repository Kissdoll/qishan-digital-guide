// 新个人主页仅桥接自身按钮至现有 Gradio 控件；现有侧边栏不参与改造。
(() => {
  if(window.personalDashboardReady)return;
  window.personalDashboardReady=true;
  const css=document.createElement('style');css.id='personal-dashboard-style';css.textContent=personalDashboardCss;document.head.append(css);
  const panels={edit:['personal-edit-form','编辑资料'],history:['personal-history','我的讲解记录'],
    feedback:['personal-feedback','我的反馈'],volunteer:['personal-volunteer','我的志愿记录'],
    prefs:['personal-preferences','偏好设置'],privacy:['personal-privacy','账号与隐私说明'],
    suggest:['personal-product-suggestion','产品建议'],password:['personal-password-form','修改密码']};
  const actions={work:'personal-work-entry',volunteer:'personal-volunteer-entry',switch:'personal-switch-user'};
  const overlay=document.createElement('div');overlay.id='personal-dashboard-overlay';overlay.setAttribute('aria-hidden','true');
  const chrome=document.createElement('div');chrome.id='personal-dashboard-chrome';
  chrome.innerHTML='<strong></strong><button type="button" id="personal-dashboard-close" aria-label="关闭个人详情">×</button>';
  document.body.append(overlay,chrome);
  let active='',opener=null,scheduled=false;
  const visible=node=>node && !node.classList.contains('hide') && getComputedStyle(node).display!=='none';
  function close(restore=true) {
    const previous=active;
    active='';
    // 关闭密码面板沿用原“取消”事件清空输入，不保留密码草稿。
    if(previous==='password') {
      const cancel=Array.from(document.querySelectorAll('#personal-password-form button')).find(button=>button.textContent.trim()==='取消');
      cancel?.click();
    }
    document.querySelectorAll('#personal-home .personal-panel-open').forEach(n=>{n.classList.remove('personal-panel-open');n.removeAttribute('role');n.removeAttribute('aria-modal');});
    overlay.classList.remove('personal-overlay-open');chrome.classList.remove('personal-overlay-open');
    if(restore && opener?.isConnected && visible(document.getElementById('personal-home')))opener.focus();
    opener=null;
  }
  function sync() {
    scheduled=false;
    if(!active)return;
    const home=document.getElementById('personal-home');
    if(!visible(home) || !home.querySelector('.personal-redesign')){close(false);return;}
    const node=document.getElementById(panels[active][0]);
    if(!node)return;
    if(!node.classList.contains('personal-panel-open'))node.classList.add('personal-panel-open');
    if(node.getAttribute('role')!=='dialog')node.setAttribute('role','dialog');
    if(node.getAttribute('aria-modal')!=='true')node.setAttribute('aria-modal','true');
    if(node.getAttribute('aria-label')!==panels[active][1])node.setAttribute('aria-label',panels[active][1]);
    // Accordion 原生内容负责表单状态和事件，打开原生头部以展示内容。
    const header=node.querySelector(':scope > button.label-wrap');
    if(header?.nextElementSibling?.style.display==='none')header.click();
  }
  function open(key,trigger) {
    if(!panels[key])return;
    close(false);active=key;opener=trigger;
    chrome.querySelector('strong').textContent=panels[key][1];
    overlay.classList.add('personal-overlay-open');chrome.classList.add('personal-overlay-open');
    sync();chrome.querySelector('button').focus();
  }
  document.addEventListener('click',event=>{
    const cancel=event.target.closest('#personal-password-form button');
    if(active==='password' && cancel?.textContent.trim()==='取消') {active='';close();return;}
    const target=event.target.closest('#personal-content [data-personal-panel],#personal-content [data-personal-action]');
    if(!target)return;
    const key=target.dataset.personalPanel;
    if(key){event.preventDefault();open(key,target);return;}
    const action=target.dataset.personalAction;
    event.preventDefault();
    if(action==='password'){document.getElementById('personal-change-password')?.click();open('password',target);}
    else if(actions[action]){close(false);document.getElementById(actions[action])?.click();}
  });
  chrome.querySelector('button').addEventListener('click',()=>close());
  overlay.addEventListener('click',()=>close());
  document.addEventListener('keydown',event=>{
    if(!active)return;
    if(event.key==='Escape'){event.preventDefault();close();return;}
    if(event.key!=='Tab')return;
    const node=document.getElementById(panels[active][0]);
    const list=[chrome.querySelector('button'),...Array.from(node?.querySelectorAll('button,input,textarea,select,[tabindex]:not([tabindex="-1"])')||[])
      .filter(el=>!el.disabled && el.getBoundingClientRect().height>0)];
    const first=list[0],last=list[list.length-1],current=document.activeElement;
    if(!list.includes(current) || (event.shiftKey && current===first)){event.preventDefault();last.focus();}
    else if(!event.shiftKey && current===last){event.preventDefault();first.focus();}
  },true);
  new MutationObserver(()=>{if(!scheduled){scheduled=true;requestAnimationFrame(sync);}})
    .observe(document.documentElement,{subtree:true,childList:true,attributes:true,attributeFilter:['class','hidden','style']});
})();

