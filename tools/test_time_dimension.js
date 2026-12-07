const assert=require('node:assert/strict');
const {presetRange,monthCells,shiftMonth}=require('../assets/time_dimension.js');
for(const [preset,start,end] of [
  ['今天','2026-10-15','2026-10-15'],['昨天','2026-10-14','2026-10-14'],
  ['近7天','2026-10-09','2026-10-15'],['近30天','2026-09-16','2026-10-15'],
  ['本月','2026-10-01','2026-10-15'],['上月','2026-09-01','2026-09-30']
]) assert.deepEqual(presetRange(preset,'2026-10-15'),{preset,start,end});
assert.deepEqual(presetRange('近30天',''),{preset:'近30天',start:'',end:''});
assert.deepEqual(presetRange('上月','2024-03-01'),{preset:'上月',start:'2024-02-01',end:'2024-02-29'});
assert.equal(shiftMonth('2026-01-31',-1),'2025-12-01');
assert.equal(monthCells('2024-02-01').filter(Boolean).length,29);
assert.equal(monthCells('2025-02-01').filter(Boolean).length,28);
assert.equal(monthCells('2026-10-01').filter(Boolean).at(-1),'2026-10-31');
console.log('PASS: date presets, inclusive 30 days, leap years, year transitions, two-month calendar cells');
