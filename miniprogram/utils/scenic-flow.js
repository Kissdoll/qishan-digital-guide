// Same max-of-linear-windows model as the website's pressureAt function.
function pressureAt(model, hour, name) {
  hour = Math.min(model.close, Math.max(model.open, hour));
  let pressure = model.base;
  for (const peak of model.peaks) {
    if (peak.name !== name) continue;
    const distance =
      hour < peak.from ? peak.from - hour : hour > peak.to ? hour - peak.to : 0;
    const weight = Math.max(0, 1 - distance / model.ramp);
    pressure = Math.max(
      pressure,
      model.base + (peak.peak - model.base) * weight,
    );
  }
  return pressure;
}
function clock(minute) {
  const h = Math.floor(minute / 60),
    m = Math.round(minute % 60);
  return String(h).padStart(2, "0") + ":" + String(m).padStart(2, "0");
}
function evaluate(model, spots, minute) {
  if (!model) return { rows: [], tip: "" };
  minute = Math.max(
    model.open * 60,
    Math.min(model.close * 60, Math.round(minute)),
  );
  const configured = new Set(model.peaks.map((peak) => peak.name));
  const rows = spots
    .filter((spot) => configured.has(spot.name))
    .map((spot) => {
      const pressure = pressureAt(model, minute / 60, spot.name);
      const level = pressure >= model.lv2 ? 2 : pressure >= model.lv1 ? 1 : 0;
      const color = ["#2f7d4f", "#d98b2b", "#c0392b"][level];
      return {
        id: spot.id,
        name: spot.name,
        pressure,
        percent: Math.round(pressure * 100),
        level,
        color,
        label: ["舒适", "较挤", "拥挤"][level],
        glow: color + "55",
        halo: Math.round(8 + 12 * pressure),
      };
    });
  const ranked = rows.slice().sort((a, b) => b.pressure - a.pressure);
  const high = ranked[0],
    low = ranked[ranked.length - 1];
  const tip = !high
    ? "当前景区暂无可推演的景点。"
    : high.pressure - low.pressure < 0.005
      ? clock(minute) + " 全场压力 " + high.percent + "%（假设曲线）"
      : clock(minute) +
        " 最挤 " +
        high.name +
        " " +
        high.percent +
        "%，最空 " +
        low.name +
        " " +
        low.percent +
        "%";
  return { rows, tip, minute, clock: clock(minute) };
}
function visitRows(visits, dateIndex, hourIndex) {
  if (!visits || !visits.values[dateIndex]) return [];
  return visits.spots.map((name, index) => ({
    name,
    visits: visits.values[dateIndex][index][hourIndex] || 0,
  }));
}
module.exports = { pressureAt, evaluate, clock, visitRows };
