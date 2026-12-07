const byId = id => document.getElementById(id);

function textElement(tag, text, className) {
  const el = document.createElement(tag);
  el.textContent = text;
  if (className) el.className = className;
  return el;
}

function connectGuide(spots) {
  const matchOrder = [...spots].sort((a, b) => b.name.length - a.name.length);
  const shortName = spot => spot.name.split("·")[0];
  const answer = byId("answer");
  const question = byId("question");

  function showAnswer(query) {
    const spot = matchOrder.find(item => query.includes(item.name)) ||
      matchOrder.find(item => shortName(item).length >= 2 && query.includes(shortName(item)));
    answer.hidden = false;
    answer.replaceChildren();
    if (!spot) {
      answer.append(textElement("p", "资料中没有匹配的景点。可以输入景点全名，或从推荐景点开始。"));
      return;
    }

    answer.append(textElement("h3", spot.name), textElement("p", spot.desc));
    if (spot.image) {
      const photo = document.createElement("img");
      photo.src = spot.image;
      photo.alt = spot.name;
      answer.append(photo);
    }
  }

  byId("guide-form").addEventListener("submit", event => {
    event.preventDefault();
    showAnswer(question.value.trim());
  });
  for (const spot of spots.filter(item => ["山门", "大雄宝殿", "石松古寺"].includes(item.name))) {
    const button = textElement("button", spot.name);
    button.type = "button";
    button.addEventListener("click", () => {
      question.value = spot.name;
      showAnswer(spot.name);
    });
    byId("suggestions").append(button);
  }
}

function drawRoutes(routes) {
  for (const route of routes) {
    const detail = document.createElement("details");
    detail.append(textElement("summary", route.name), textElement("small", "约 " + route.hours + " 小时 · " + route.target));
    const stops = document.createElement("ol");
    for (const stop of route.stops) {
      const row = textElement("li", stop.spot);
      if (stop.tip) row.append(textElement("small", stop.tip));
      stops.append(row);
    }
    detail.append(stops);
    byId("route-list").append(detail);
  }
}

function drawReviews(reviews) {
  for (const review of reviews) {
    const item = document.createElement("article");
    item.append(textElement("h3", review.spot || "景区评价"),
      textElement("p", `${review.rating} / 5 分`, "rating"),
      textElement("p", review.comment),
      textElement("small", review.timestamp.slice(0, 10)));
    byId("review-list").append(item);
  }
}

async function loadPreview() {
  const response = await fetch("guide-data.json");
  if (!response.ok) throw new Error("Could not load guide content");
  const { spots, routes, reviews } = await response.json();
  connectGuide(spots);
  drawRoutes(routes);
  drawReviews(reviews);
}

loadPreview().catch(() => {
  byId("status").textContent = "景点资料暂时无法加载，请刷新网页再试。";
});
