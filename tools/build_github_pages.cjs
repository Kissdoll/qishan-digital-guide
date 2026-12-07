// Build a static preview from the same public snapshots as the mini-program.
const fs = require("node:fs");
const path = require("node:path");
const source = require("../miniprogram/utils/scenic-content");
const visitorData = require("../miniprogram/utils/visitor-demo-data");

const root = path.resolve(__dirname, "..");
const out = path.resolve(process.argv[2] || path.join(root, "site-dist"));
if (out === root || fs.existsSync(path.join(out, ".git"))) {
  throw new Error("The Pages output must be a separate directory");
}

function write(file, contents) {
  const target = path.join(out, file);
  fs.mkdirSync(path.dirname(target), { recursive: true });
  fs.writeFileSync(target, contents, "utf8");
}

function copy(file, destination = file) {
  const target = path.join(out, destination);
  fs.mkdirSync(path.dirname(target), { recursive: true });
  fs.copyFileSync(path.join(root, file), target);
}

for (const file of ["index.html", "guide.css", "guide.js"]) copy("deploy/pages/" + file, file);
for (const file of ["leaflet.css", "leaflet.js", "scenic_map.jpg"]) copy("assets/" + file);
for (const file of fs.readdirSync(path.join(root, "assets", "spots"))) {
  if (/^[a-z0-9_]+\.jpg$/i.test(file)) copy("assets/spots/" + file);
}
copy("assets/spots/shanmen.jpg", "images/welcome.jpg");
copy("miniprogram/assets/guide/temple.png", "images/temple.png");
const map = fs.readFileSync(path.join(root, "assets", "scenic_map.html"), "utf8")
  .replace("let mode = 'geo';", "let mode = 'guide';")
  .replace('id="btnGeo" class="on" aria-pressed="true"', 'id="btnGeo" aria-pressed="false"')
  .replace('id="btnGuide" aria-pressed="false"', 'id="btnGuide" class="on" aria-pressed="true"');
write("assets/scenic_map.html", map);

const spots = source.spots.map(({ name, desc, images }) => {
  const file = images?.[0];
  const image = /^\/assets\/scenic\/[a-z0-9]+\.jpg$/.test(file || "") ? file.slice(1) : "";
  if (image) copy("miniprogram/" + image, image);
  return { name, desc, image };
});
const routes = source.routes.map(({ name, hours, target, stops }) => ({
  name, hours, target, stops: stops.map(({ spot, tip }) => ({ spot, tip })),
}));
const reviews = visitorData.synthetic ? visitorData.reviews.filter(review => review.is_demo)
  .slice(0, 6).map(({ spot, rating, comment, timestamp }) => ({ spot, rating, comment, timestamp })) : [];
write("guide-data.json", JSON.stringify({ spots, routes, reviews }));
write(".nojekyll", "");
console.log("GitHub Pages preview generated in " + out);
