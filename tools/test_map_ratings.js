// 无第三方依赖；执行真实地图评分脚本，验证排序及 DOM 原位更新。
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const source = fs.readFileSync(path.join(__dirname, '../assets/scenic_map.html'), 'utf8');
// 全部内联脚本均需通过语法检查。
for (const match of source.matchAll(/<script(?:\s[^>]*)?>([\s\S]*?)<\/script>/g)) new vm.Script(match[1]);
const block = source.slice(source.indexOf('let SPOT_RATINGS = {};'), source.indexOf('function renderList()'));
function row(name) {
  const badge = {classList: {toggle() {}}, textContent: ''};
  const rank = {textContent: ''};
  return {dataset: {name}, badge, rank, pressure: '42%', image: {}, onclick() {}, route: true,
          querySelector: selector => selector === '.rank' ? rank : badge};
}
const rows = ['A', 'B', 'C', 'D'].map(row);
const list = {
  children: [...rows], scrollTop: 73,
  contains: x => rows.includes(x),
  insertBefore(el, before) {
    this.children.splice(this.children.indexOf(el), 1);
    const index = before ? this.children.indexOf(before) : this.children.length;
    this.children.splice(index, 0, el);
  }
};
let signal = '', interval, pagehide;
const pins = new Map(rows.map((r, i) => {
  const number = {textContent: String(i + 1)};
  const marker = {setAttribute(name, value) {this[name] = value;}};
  return ['pin-' + (i + 1) * 11, {number, marker, querySelector: () => number, closest: () => marker}];
}));
const originalPin = pins.get('pin-44');
const document = {activeElement: rows[1], getElementById: id => pins.get(id)};
const parentDocument = {querySelector(selector) {
  return selector === 'gradio-app' ? null : {textContent: signal};
}};
const context = vm.createContext({
  ATTRACTIONS: rows.map((r, i) => ({name: r.dataset.name, num: (i + 1) * 11})), document,
  $: name => name === 'list' ? list : null,
  window: {parent: {document: parentDocument}, addEventListener: (name, cb) => {pagehide = cb;}},
  setInterval: cb => {interval = cb; return 1;}, clearInterval: () => {}
});
vm.runInContext(block, context);
const run = s => vm.runInContext(s, context);
run('SPOT_RATINGS = {A:{avg:4.31,count:3}, B:{avg:4.34,count:3}, C:{avg:4.34,count:3}}');
assert.equal(run('sortedListAttractions().map(a=>a.name).join()'), 'B,C,A,D');
assert.equal(run('ATTRACTIONS.map(a=>a.name).join()'), 'A,B,C,D');
assert.equal(run('ratingLabel("A")'), '★4.3');
assert.equal(run('ratingLabel("D")'), '暂无评分');
run('syncListRatings()');
assert.deepEqual(list.children.map(r => r.dataset.name), ['B', 'C', 'A', 'D']);
assert.equal(list.children[0], rows[1]);
assert.equal(document.activeElement, rows[1]);
assert.equal(list.scrollTop, 73);
assert.equal(rows[1].pressure, '42%');
assert.equal(rows[1].route, true);
assert.equal(typeof rows[1].onclick, 'function');
assert.equal(String(rows[1].rank.textContent), '1');
assert.equal(String(pins.get('pin-22').number.textContent), '1');
assert.equal(String(pins.get('pin-11').number.textContent), '3');
assert.equal(pins.get('pin-22').marker['aria-label'], '评分排名第 1 名：B');
signal = JSON.stringify({D: {avg: 5, count: 1}});
run('startRatingLink()');
assert.equal(list.children[0], rows[3]);
assert.equal(rows[3].badge.textContent, '★5.0');
assert.equal(pins.get('pin-44'), originalPin);
assert.equal(String(originalPin.number.textContent), '1');
assert.equal(String(rows[3].rank.textContent), '1');
assert.equal(run('ATTRACTIONS.map(a=>a.num).join()'), '11,22,33,44');
signal = '{}'; interval();
assert.deepEqual(list.children.map(r => r.dataset.name), ['A', 'B', 'C', 'D']);
assert.ok(rows.every(r => r.badge.textContent === '暂无评分'));
assert.equal(String(originalPin.number.textContent), '4');
signal = 'invalid JSON'; interval();
assert.deepEqual(list.children.map(r => r.dataset.name), ['A', 'B', 'C', 'D']);
assert.equal(typeof pagehide, 'function');
console.log('PASS: syntax, exact-average sorting, ties, unrated fallback, live list/map rank updates, stable IDs and DOM/event/pressure preservation');
