  // 固定视窗内滚动；按记录 ID 测量行高，不假定评论或展开回复的高度相同。
  (() => {
    if (window.reviewScrollReady) return;
    window.reviewScrollReady=true;
    const style=document.createElement('style');style.id='review-scroll-styles';
    style.textContent=reviewScrollCss;document.head.appendChild(style);
    const controllers=new Map();
    let scheduled=false;
    function schedule() {
      if (scheduled) return;
      scheduled=true;requestAnimationFrame(() => {
        scheduled=false;
        document.querySelectorAll('#visitor-feedback-tab .review-scroll-viewport').forEach(viewport => {
          if (!controllers.has(viewport)) controllers.set(viewport,new ReviewStream(viewport));
          controllers.get(viewport).sync();
        });
        for (const [node,control] of controllers) if (!node.isConnected) {control.destroy();controllers.delete(node);}
      });
    }
    class ReviewStream {
      constructor(viewport) {
        viewport.tabIndex=0;viewport.setAttribute('role','region');viewport.setAttribute('aria-label','游客评论列表，使用滚动条或方向键查看全部评论');
        this.node=viewport;this.ids=[];this.prefix=[0];this.heights=new Map();
        this.start=0;this.token='';this.size=10;this.pending=null;this.timer=0;this.serial=0;
        this.resize=new ResizeObserver(schedule);this.resize.observe(viewport);
        viewport.addEventListener('scroll',() => {
          clearTimeout(this.timer);this.timer=setTimeout(() => this.request(),75);
        },{passive:true});
      }
      destroy() {this.resize.disconnect();clearTimeout(this.timer);}
      meta() {
        const node=this.node.parentElement.querySelector('.review-stream-meta [data-review-stream]');
        try {return node ? JSON.parse(node.dataset.reviewStream) : null;} catch (_) {return null;}
      }
      rows() {
        return Array.from(this.node.querySelectorAll('.feedback-thread')).filter(row => row.getBoundingClientRect().height > 0)
          .map(row => ({node:row,id:row.querySelector('.review-rich-content [data-review-id]')?.dataset.reviewId || ''}));
      }
      indexAt(y) {
        let low=0,high=this.ids.length;
        while (low<high) {const mid=(low+high)>>>1;if (this.prefix[mid+1] <= y) low=mid+1;else high=mid;}
        return Math.max(0,Math.min(low,this.ids.length-1));
      }
      spacer(which,height) {
        const node=this.node.querySelector('[data-review-' + which + ']');
        const value=Number(Math.max(0,height).toFixed(2))+'px';
        if (node && node.style.height !== value) node.style.height=value;
      }
      sync() {
        const meta=this.meta();if (!meta || !Array.isArray(meta.ids)) return;
        if (this.pending !== null && meta.token === this.token && meta.start !== this.pending && meta.ids.length === this.ids.length) return;
        const rows=this.rows(),expected=meta.ids.slice(meta.start,meta.start+meta.size);
        // 元数据和原生卡片由两条事件返回，二者都到达之后再确认窗口。
        if (rows.length !== expected.length || rows.some((r,i) => r.id !== expected[i])) return;
        const reset=meta.token !== this.token;
        const oldIndex=this.indexAt(this.node.scrollTop);
        const anchor=this.ids[oldIndex],offset=this.node.scrollTop-(this.prefix[oldIndex] || 0);
        for (const row of rows) {
          const computed=getComputedStyle(row.node);
          const height=row.node.getBoundingClientRect().height + (parseFloat(computed.marginBottom)||0)*(parseFloat(computed.zoom)||1);
          this.heights.set(row.id,Math.max(80,height));this.resize.observe(row.node);
        }
        this.ids=meta.ids;this.start=meta.start;this.size=meta.size;this.token=meta.token;this.spot=meta.spot;
        this.prefix=[0];for (const id of this.ids) this.prefix.push(this.prefix[this.prefix.length-1]+(this.heights.get(id)||144));
        this.spacer('before',this.prefix[this.start]);
        this.spacer('after',this.prefix[this.ids.length]-this.prefix[this.start+rows.length]);
        const empty=this.node.querySelector('.review-stream-empty');
        if (empty) empty.hidden=!!this.ids.length;
        this.pending=null;
        if (this.node.dataset.reviewPending !== 'false') this.node.dataset.reviewPending='false';
        if (reset && !meta.preserveAnchor) this.node.scrollTop=0;
        else if (anchor && (!reset || this.node.scrollTop>0)) {
          const index=this.ids.indexOf(anchor);
          if (index>=0) {
            const next=this.prefix[index]+offset;
            if (Math.abs(this.node.scrollTop-next)>1) this.node.scrollTop=next;
          }
        }
        this.request();
      }
      request() {
        if (!this.ids.length || this.pending !== null || this.node.clientHeight <= 0 || this.node.getBoundingClientRect().height <= 0) return;
        const first=this.indexAt(this.node.scrollTop),last=this.indexAt(this.node.scrollTop+this.node.clientHeight);
        if (first >= this.start && last < this.start+this.size-2) return;
        const next=Math.max(0,Math.min(first-2,Math.max(0,this.ids.length-this.size)));
        if (next === this.start) return;
        const input=this.node.parentElement.querySelector('.review-scroll-signal textarea, .review-scroll-signal input');
        if (!input) return;
        this.pending=next;this.node.dataset.reviewPending='true';
        // 复用控件前结束旧输入框的焦点，避免继续在另一条评论下输入。
        if (this.node.contains(document.activeElement) && document.activeElement.matches('textarea,input')) document.activeElement.blur();
        const value=JSON.stringify({start:next,token:this.token,spot:this.spot,serial:++this.serial});
        const prototype=input.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
        Object.getOwnPropertyDescriptor(prototype,'value').set.call(input,value);
        input.dispatchEvent(new Event('input',{bubbles:true}));
      }
    }
    new MutationObserver(schedule).observe(document.documentElement,{subtree:true,childList:true});
    schedule();
  })();
