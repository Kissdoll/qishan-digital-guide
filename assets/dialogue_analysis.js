// Gradio 的已选页签不派发 select，补充重复点击标题的刷新入口。
(() => {
  if (window.guideDialogueAnalysisReady) return;
  window.guideDialogueAnalysisReady = true;
  let sequence = 0;
  document.addEventListener('click', event => {
    const title = event.target.closest?.('#dialogue-analysis-tab-button, #admin-suggestion-tab-button');
    // 捕获阶段读取切换前的状态，首次进入仍由原生 select 处理，避免重复查询。
    if (!title || title.getAttribute('aria-selected') !== 'true' || title.disabled) return;
    const signal = title.id === 'admin-suggestion-tab-button' ? '#admin-suggestion-refresh' : '#dialogue-analysis-refresh';
    const input = document.querySelector(signal + ' textarea, ' + signal + ' input');
    if (!input) return;
    const prototype = input.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    Object.getOwnPropertyDescriptor(prototype, 'value').set.call(input, String(++sequence));
    input.dispatchEvent(new Event('input', {bubbles:true}));
  }, true);
})();
