/* Minimal dependency-free SVG neighborhood renderer for the World Explorer. Reads /api/neighborhood. */
(function () {
  "use strict";
  var svg = document.getElementById("graph-svg");
  if (!svg) return;
  var NS = "http://www.w3.org/2000/svg";
  var W = 800, H = 450;
  svg.setAttribute("viewBox", "0 0 " + W + " " + H);

  function el(name, attrs, parent) {
    var node = document.createElementNS(NS, name);
    for (var k in attrs) node.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(node);
    return node;
  }

  // Concentric layout by hop distance, then a few relaxation steps to reduce overlap.
  function layout(nodes) {
    var rings = {};
    nodes.forEach(function (n) { (rings[n.distance] = rings[n.distance] || []).push(n); });
    var maxD = Math.max.apply(null, nodes.map(function (n) { return n.distance; }));
    var step = Math.min(W, H) / 2 / (maxD + 0.6);
    Object.keys(rings).forEach(function (d) {
      var ring = rings[d];
      ring.forEach(function (n, i) {
        var angle = (2 * Math.PI * i) / ring.length - Math.PI / 2 + (d % 2) * 0.3;
        var r = d === "0" ? 0 : step * d;
        n.x = W / 2 + r * Math.cos(angle) * (W / H) * 0.75;
        n.y = H / 2 + r * Math.sin(angle);
      });
    });
  }

  function draw(data) {
    var byId = {};
    data.nodes.forEach(function (n) { byId[n.id] = n; });
    layout(data.nodes);
    while (svg.firstChild) svg.removeChild(svg.firstChild);
    data.edges.forEach(function (e) {
      var a = byId[e.from_entity_id], b = byId[e.to_entity_id];
      if (!a || !b) return;
      var line = el("line", {
        "class": "edge edge-" + e.relationship_basis + " edge-" + e.status,
        x1: a.x, y1: a.y, x2: b.x, y2: b.y
      }, svg);
      el("title", {}, line).textContent = (e.relationship_type || "related") + " (" + e.relationship_basis + ")";
    });
    data.nodes.forEach(function (n) {
      var link = el("a", { href: "/records/" + encodeURIComponent(n.id) }, svg);
      var g = el("g", {
        "class": "node status-" + n.status + (n.id === data.focus_id ? " focus" : ""),
        transform: "translate(" + n.x + "," + n.y + ")"
      }, link);
      el("circle", { r: n.id === data.focus_id ? 16 : 11 }, g);
      var label = n.title || n.id;
      el("text", { y: 28 }, g).textContent = label.length > 24 ? label.slice(0, 23) + "\u2026" : label;
      el("title", {}, g).textContent = n.kind + ": " + label + " [" + n.status + "]";
    });
  }

  fetch(svg.getAttribute("data-src"), { headers: { Accept: "application/json" } })
    .then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); })
    .then(draw)
    .catch(function (err) {
      el("text", { x: W / 2, y: H / 2, "text-anchor": "middle" }, svg).textContent = "Graph failed to load: " + err.message;
    });
})();
