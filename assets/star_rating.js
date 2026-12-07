(() => {
  if (window.guideStarRatings) return;
  const style = document.createElement('style');
  style.textContent = starRatingCss;
  document.head.appendChild(style);
  const widgets = new Map();
  function read(inputs) {
    const checked = inputs.find(input => input.checked);
    if (!checked) return null;
    // Radio values are Gradio option indexes; labels hold the numeric score.
    const text = checked.closest('label')?.textContent.trim();
    const score = Number(text);
    return score >= 0.5 && score <= 5 ? score : null;
  }
  function nextScore(current, star) {
    return current === star - 0.5 ? star : star - 0.5;
  }
  function enhance(root) {
    const inputs = Array.from(root.querySelectorAll('input[type="radio"]'));
    if (inputs.length !== 10) return;
    let state = widgets.get(root);
    if (state && state.inputs.every((input, index) => input === inputs[index]) && state.control.isConnected) {
      state.render();
      return;
    }
    state?.control.remove();
    state?.hint.remove();
    const control = document.createElement('div');
    control.className = 'star-rating-control';
    const buttons = document.createElement('div');
    buttons.className = 'star-rating-buttons';
    buttons.setAttribute('role', 'group');
    buttons.setAttribute('aria-label', '选择星级评分');
    const value = document.createElement('span');
    value.className = 'star-rating-value';
    value.setAttribute('aria-live', 'polite');
    const hint = document.createElement('p');
    hint.className = 'star-rating-hint';
    hint.textContent = '点击星星选半分，再点同一颗选整分';
    const fills = [];
    for (let star = 1; star <= 5; star++) {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'star-rating-button';
      const glyph = document.createElement('span');
      glyph.className = 'rating-star-glyph';
      glyph.setAttribute('aria-hidden', 'true');
      glyph.textContent = '☆';
      const fill = document.createElement('span');
      fill.textContent = '★';
      glyph.appendChild(fill);
      button.appendChild(glyph);
      fills.push({button, fill, star});
      button.addEventListener('click', () => {
        const score = nextScore(read(inputs), star);
        const input = inputs.find(item => Number(item.closest('label')?.textContent.trim()) === score);
        input?.click();
        render();
      });
      buttons.appendChild(button);
    }
    control.append(buttons, value);
    // Hide only native option labels, preserving the field label and Gradio state.
    for (const input of inputs) input.closest('label')?.classList.add('star-rating-native');
    root.append(control, hint);
    root.classList.add('star-rating-ready');
    let previous;
    function render() {
      const score = read(inputs);
      if (score === previous) return;
      previous = score;
      for (const {button, fill, star} of fills) {
        fill.style.width = `${Math.max(0, Math.min(1, (score || 0) - star + 1)) * 100}%`;
        button.setAttribute('aria-pressed', String(score === star || score === star - 0.5));
        button.setAttribute('aria-label', `第${star}颗星，点击选${nextScore(score, star)}分`);
        button.title = `点击选${nextScore(score, star)}分`;
      }
      value.textContent = score === null ? '未评分' : `${score} 分`;
    }
    widgets.set(root, {inputs, control, hint, render});
    render();
  }
  function sync() {
    for (const root of widgets.keys()) if (!root.isConnected) widgets.delete(root);
    document.querySelectorAll('.star-rating').forEach(enhance);
  }
  window.guideStarRatings = {sync, nextScore};
  sync();
  // Native checked properties can change without DOM mutation on server resets.
  window.setInterval(sync, 200);
})();
