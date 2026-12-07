  // 原生页签留在原来的父节点和事件链中，只改变呈现方式。
  (() => {
    if (window.guideSidebarNavigation) return;
    window.guideSidebarNavigation = true;
    const css = document.createElement('style');
    css.id = 'guide-sidebar-styles';
    css.textContent = guideSidebarCss;
    document.head.appendChild(css);
    const paths = {
      guide:'<path d="M4 5h16v11H9l-5 4V5Z"/><path d="m10 8 1 2 2 1-2 1-1 2-1-2-2-1 2-1 1-2Z"/>',
      map:'<path d="m3 5 6-2 6 2 6-2v16l-6 2-6-2-6 2V5Z"/><path d="M9 3v16m6-14v16"/>',
      route:'<circle cx="6" cy="5" r="2"/><circle cx="18" cy="19" r="2"/><path d="M6 7v5c0 4 12-4 12 2v3"/>',
      reviews:'<path d="M4 4h16v12H9l-5 4V4Z"/><path d="M8 8h8m-8 4h5"/>',
      ops:'<path d="M4 3v18h17M8 16v-5m5 5V7m5 9V4"/>',
      admin:'<path d="M4 6h16M4 12h16M4 18h16"/><circle cx="8" cy="6" r="2"/><circle cx="16" cy="12" r="2"/><circle cx="10" cy="18" r="2"/>',
      volunteer:'<path d="m12 20-8-8a5 5 0 0 1 8-6 5 5 0 0 1 8 6l-8 8Z"/><path d="m8 12 3 3 5-5"/>',
      work:'<rect x="3" y="7" width="18" height="14" rx="2"/><path d="M8 7V3h8v4M3 12l9 3 9-3m-9 1v4"/>',
      personal:'<circle cx="12" cy="8" r="4"/><path d="M4 22v-3a8 8 0 0 1 16 0v3"/>',
      temple:'<path d="m3 9 9-6 9 6M4 10h16M6 10v10m6-10v10m6-10v10M3 21h18M7 6h10"/>',
      menu:'<path d="M4 6h16M4 12h16M4 18h16"/>',
      collapse:'<path d="m14 6-6 6 6 6"/>'
    };
    const sections = {'AI 数字导游':'guide','景区地图':'map','游览偏好':'route','游客评论区':'reviews',
      '运营数据':'ops','后台管理':'admin','志愿者专区':'volunteer','工作反馈':'work','景区管理中心':'temple'};
    const svg = key => '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + paths[key] + '</svg>';
    const shell = document.createElement('aside');
    shell.id = 'guide-sidebar-shell';
    shell.setAttribute('aria-label','应用侧边栏');
    shell.innerHTML = '<div class="guide-sidebar-brand"><span class="guide-sidebar-emblem">' + svg('temple')
      + '</span><div><strong>旗山万佛寺</strong><small>AI SCENIC GUIDE</small></div></div>'
      + '<button type="button" id="guide-sidebar-collapse" aria-label="隐藏侧边栏" title="隐藏侧边栏">'
      + svg('collapse') + '</button>'
      + '<div class="guide-sidebar-caption">板块导航</div>'
      + '<div class="guide-sidebar-bottom"><button type="button" id="guide-sidebar-personal">' + svg('personal')
      + '<span>个人中心</span></button><div class="guide-sidebar-note"><strong>智游旗山，慧解万佛。</strong>'
      + '<p>让每一处风景都有故事，<br>让每一次游览更有温度。</p></div></div>';
    const toggle = document.createElement('button');
    toggle.id = 'guide-sidebar-toggle'; toggle.type = 'button'; toggle.innerHTML = svg('menu');
    const backdrop = document.createElement('div'); backdrop.id = 'guide-sidebar-backdrop';
    backdrop.setAttribute('aria-hidden','true');
    document.body.append(shell,toggle,backdrop);
    const personalButton = shell.querySelector('#guide-sidebar-personal');
    const collapseButton = shell.querySelector('#guide-sidebar-collapse');
    const narrow = window.matchMedia('(max-width:1000px)');
    // open 只服务窄屏抽屉；collapsed 只服务宽屏「隐藏侧栏」。
    // 两个状态分开存：混用一个变量会让「手机上收起抽屉」把宽屏的偏好一起改掉。
    let open = false, collapsed = false, pendingSection = '', scheduled = false;
    function attr(node,name,value) {if (node.getAttribute(name) !== value) node.setAttribute(name,value);}
    function flag(node,name,value) {if (node.classList.contains(name) !== value) node.classList.toggle(name,value);}
    function shown(node) {return !!node && !node.classList.contains('hide') && !node.hidden && node.style.display !== 'none';}
    function buttons(nav) {
      return Array.from(nav.querySelectorAll(':scope > button[role="tab"]'))
        .filter(button => !button.disabled && shown(button) && button.getAttribute('aria-hidden') !== 'true'
          && getComputedStyle(button).display !== 'none');
    }
    function setOpen(value,focus=false) {
      open = value; sync();
      if (focus) {
        const nav = document.querySelector('#main-tabs > .tab-nav');
        const target = value && nav ? buttons(nav)[0] : toggle;
        if (target) target.focus();
      }
    }
    function setCollapsed(value,focus=false) {
      collapsed = value; sync();
      // 收起后侧栏整体 inert，焦点必须跟着走：展开时回到侧栏里的收起按钮，
      // 收起时落到浮出的菜单按钮上，键盘用户不会丢位置。
      if (focus) (value ? toggle : collapseButton).focus();
    }
    function sync() {
      scheduled = false;
      const header = document.getElementById('app-header');
      const tabs = document.getElementById('main-tabs');
      const nav = tabs && tabs.querySelector(':scope > .tab-nav');
      const active = shown(header) && !!nav;
      const personal = active && shown(document.getElementById('personal-home'));
      flag(document.body,'guide-sidebar-mode',active);
      flag(document.body,'guide-sidebar-personal',personal);
      if (!active) {open=false;pendingSection='';collapsed=false;}
      // 窄屏用的是抽屉（open），宽屏的 collapsed 不能带到窄屏去 —— 否则
      // 从宽屏收起再缩小窗口，抽屉会带着一个无意义的「已收起」类，行为看运气。
      if (narrow.matches && collapsed) collapsed=false;
      flag(document.body,'guide-sidebar-open',active && narrow.matches && open);
      flag(document.body,'guide-sidebar-collapsed',active && !narrow.matches && collapsed);
      const hidden = !active || (narrow.matches ? !open : collapsed);
      shell.inert = hidden;
      attr(shell,'aria-hidden',String(hidden));
      attr(toggle,'aria-label', narrow.matches ? (open ? '收起板块导航' : '展开板块导航')
                                               : (collapsed ? '展开侧边栏' : '收起侧边栏'));
      attr(toggle,'aria-expanded',String(active && (narrow.matches ? open : !collapsed)));
      attr(toggle,'aria-controls','guide-sidebar-tablist');
      attr(personalButton,'aria-current',personal ? 'page' : 'false');
      // The service name may wrap after a service-area switch or font resize.
      // Keep the fixed native tab list below the caption's actual lower edge.
      if (active) {
        const caption=shell.querySelector('.guide-sidebar-caption');
        const bounds=caption.getBoundingClientRect();
        if (bounds.height>0) {
          const top=Math.ceil(bounds.bottom+10)+'px';
          if (document.body.style.getPropertyValue('--guide-sidebar-nav-top')!==top)
            document.body.style.setProperty('--guide-sidebar-nav-top',top);
        }
      }
      const title = header && header.querySelector('.top-title');
      if (nav) {
        attr(nav,'id','guide-sidebar-tablist');
        attr(nav,'aria-label','板块导航');
        attr(nav,'aria-orientation','vertical');
        attr(nav,'aria-hidden',String(hidden));
        nav.inert = hidden;
        for (const button of buttons(nav)) {
          const key = sections[button.textContent.trim()];
          if (!key) continue;
          const icon = 'url("data:image/svg+xml,' + encodeURIComponent(svg(key).replace(/currentColor/g,'black')) + '")';
          if (button.style.getPropertyValue('--sidebar-icon') !== icon) button.style.setProperty('--sidebar-icon',icon);
          attr(button,'data-sidebar-section',key);
        }
        if (title) {
          if (!title.dataset.sidebarOriginal) title.dataset.sidebarOriginal=title.textContent;
          const selected = buttons(nav).find(button => button.getAttribute('aria-selected') === 'true');
          const caption = active ? (personal ? '个人中心' : selected ? selected.textContent.trim() : 'AI 数字导游') : title.dataset.sidebarOriginal;
          if (title.textContent !== caption) title.textContent=caption;
        }
        if (pendingSection && !personal && shown(tabs)) {
          const next = buttons(nav).find(button => button.textContent.trim() === pendingSection);
          pendingSection='';
          if (next) {next.click();next.focus();}
        }
      }
    }
    function schedule() {if (!scheduled) {scheduled=true;requestAnimationFrame(sync);}}
    // 同一个按钮两种职责：窄屏开合抽屉，宽屏开合整条侧栏。
    toggle.addEventListener('click',() => {
      if (narrow.matches) setOpen(!open,true); else setCollapsed(!collapsed,true);
    });
    collapseButton.addEventListener('click',() => setCollapsed(true,true));
    backdrop.addEventListener('click',() => setOpen(false,true));
    personalButton.addEventListener('click',() => {
      const entry=document.getElementById('personal-home-btn');
      if (entry) entry.click();
      setOpen(false);
    });
    document.addEventListener('click',event => {
      const button=event.target.closest('#main-tabs > .tab-nav > button[role="tab"]');
      if (!button || !document.body.classList.contains('guide-sidebar-mode')) return;
      if (shown(document.getElementById('personal-home'))) {
        event.preventDefault();event.stopImmediatePropagation();
        const back=document.getElementById('personal-back');
        const waiting=!!pendingSection;
        pendingSection=button.textContent.trim();
        if (back && !waiting) back.click();
      }
      setOpen(false);
    },true);
    document.addEventListener('keydown',event => {
      if (!document.body.classList.contains('guide-sidebar-mode')) return;
      const nav=document.querySelector('#main-tabs > .tab-nav');
      if (!nav) return;
      if (event.key === 'Escape' && open) {event.preventDefault();setOpen(false,true);return;}
      if (narrow.matches && open && event.key === 'Tab') {
        const focusable=[toggle,...buttons(nav),personalButton];
        const index=focusable.indexOf(document.activeElement);
        // 页签仍位于主内容节点中；逐次控制 Tab，避免焦点进入抽屉后方的表单。
        event.preventDefault();
        const next=index < 0 ? (event.shiftKey ? focusable.length-1 : 0)
          : (index + (event.shiftKey ? focusable.length-1 : 1)) % focusable.length;
        focusable[next].focus();
        return;
      }
      const current=event.target.closest('#main-tabs > .tab-nav > button[role="tab"]');
      if (current && ['ArrowDown','ArrowUp','Home','End'].includes(event.key)) {
        const list=buttons(nav),index=list.indexOf(current);
        const next=event.key === 'Home' ? list[0] : event.key === 'End' ? list[list.length-1]
          : list[(index + (event.key === 'ArrowDown' ? 1 : list.length-1)) % list.length];
        if (next) {event.preventDefault();event.stopImmediatePropagation();next.focus();next.click();}
      }
    },true);
    narrow.addEventListener('change',() => {open=false;collapsed=false;sync();});
    const brandSize=new ResizeObserver(schedule);
    brandSize.observe(shell.querySelector('.guide-sidebar-brand'));
    brandSize.observe(shell.querySelector('.guide-sidebar-caption'));
    window.addEventListener('resize',schedule);
    new MutationObserver(schedule).observe(document.documentElement,
      {subtree:true,childList:true,attributes:true,attributeFilter:['class','style','aria-selected','hidden']});
    sync();
  })();
