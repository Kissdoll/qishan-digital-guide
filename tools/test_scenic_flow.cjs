const fs = require("node:fs"),
  vm = require("node:vm"),
  assert = require("node:assert/strict"),
  path = require("node:path");
const root = path.resolve(__dirname, "..");
const flow = require("../miniprogram/utils/scenic-flow");
const boot = require("../miniprogram/utils/scenic-content");
const seed = require("../miniprogram/utils/visitor-demo-data");
const web = fs.readFileSync(path.join(root, "assets/scenic_map.html"), "utf8");
const model = web.match(/const FLOW_MODEL\s*=\s*(\{[\s\S]*?\n\});/)[1];
const source = web.match(/function pressureAt\(h, name\) \{[\s\S]*?\n\}/)[0];
const reference = {};
vm.runInNewContext(
  "const FLOW_MODEL=" + model + ";" + source + ";this.pressureAt=pressureAt",
  reference,
);
for (const spot of boot.spots)
  for (let hour = -1; hour <= 25; hour += 0.125)
    assert.ok(
      Math.abs(
        flow.pressureAt(boot.flow_model, hour, spot.name) -
          reference.pressureAt(hour, spot.name),
      ) < 1e-12,
      spot.name + " @ " + hour,
    );
assert.ok(
  flow.evaluate(boot.flow_model, boot.spots, 420).tip.includes("全场压力"),
);
const noon = flow.evaluate(boot.flow_model, boot.spots, 720);
assert.equal(noon.rows.find((row) => row.name === "素食餐厅").percent, 100);
assert.equal(noon.rows.find((row) => row.name === "素食餐厅").level, 2);
assert.equal(flow.evaluate(boot.flow_model, boot.spots, 3000).clock, "19:00");
assert.ok(!boot.spots.some((row) => row.name === "万佛殿"));
assert.ok(!JSON.stringify(seed).includes("万佛殿"));
assert.ok(seed.reviews.length > 0);
assert.ok(seed.visits.source_records > 0);
assert.equal(flow.visitRows(seed.visits, 0, 0).length, boot.spots.length);
assert.ok(
  seed.reviews.every(
    (row) => row.is_demo && !("username" in row) && !("user_id" in row),
  ),
);
console.log(
  "PASS: native pressure matches website across all spots/times; public demo export and retirement guards.",
);
