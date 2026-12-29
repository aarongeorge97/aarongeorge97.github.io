/* Draws saved results from data.json. No tracking, no storage, no libraries. */
fetch("data.json").then(function (r) { return r.json(); }).then(function (D) {
  var $ = function (i) { return document.getElementById(i); };
  function el(tag, text, cls) { var e = document.createElement(tag); if (text != null) e.textContent = text; if (cls) e.className = cls; return e; }
  function usd(n) { return "$" + n.toLocaleString("en-US"); }
  function shuffle(a) { for (var i = a.length - 1; i > 0; i--) { var j = Math.floor(Math.random() * (i + 1)), t = a[i]; a[i] = a[j]; a[j] = t; } return a; }
  var RULE = { chilled: 1, probe: 2, frozen: 3, order: 4, units: 5, shelf: 6, weight: 7, credit: 8, swap: 9, route: 10, paper: 11, recall: 12 };
  var SAY = { go: "Let it go", hold: "Hold it", ask: "Ask a person" }, STAMP = { go: "GO", hold: "HOLD", ask: "ASK" }, INK = { go: "#2f6b4f", hold: "#b4493a", ask: "#8a6d3b" };
  var SIZE = ["Haiku", "Sonnet", "Opus"]; /* smallest first; a model not listed here goes to the front */
  var pairs = {}; D.calls.forEach(function (c) { (pairs[c.pair] = pairs[c.pair] || []).push(c); });
  var models = Object.keys(D.runs).filter(function (k) { return /\|rules$/.test(k); }).map(function (k) { return k.split("|")[0]; })
    .sort(function (a, b) { return SIZE.indexOf(a.split(" ")[0]) - SIZE.indexOf(b.split(" ")[0]); });
  function ruleOf(c) { return RULE[c.pair.split("-")[0]]; }
  function cost(c, a) { return a === "ask" ? D.ask_cost : a === c.answer ? 0 : a === "go" ? c.miss : c.delay; }

  var shift, i, log, yard = document.querySelector(".yard");
  function deal() {
    var names = shuffle(Object.keys(pairs)), first = [], second = [], seen = {};
    function take(basis, n) { names.forEach(function (p) { var fam = p.split("-")[0]; if (n && pairs[p][0].basis === basis && !seen[fam]) { seen[fam] = 1; n--; var t = shuffle(pairs[p].slice()); first.push(t[0]); second.push(t[1]); } }); }
    take("house", 3); take("public", 2);
    shift = shuffle(first).concat(shuffle(second)); i = 0; log = [];
    $("end").hidden = true; yard.hidden = false; rules(false); show(false);
  }
  function rules(on) {
    var r = $("rules"); r.replaceChildren(el("h3", on ? "House rules" : "House rules: not written down"));
    if (on) { var ol = el("ol"); D.rules.forEach(function (t) { ol.append(el("li", t)); }); r.append(ol); }
    else r.append(el("p", "They exist. Someone here knows them. Use your judgement for the first five calls."));
    $("sheet").setAttribute("opacity", on ? 1 : 0);
  }
  function spent() { return log.reduce(function (s, x) { return s + x.cost; }, 0); }
  function show(focus) {
    var c = shift[i]; if (i === 5) rules(true);
    document.querySelectorAll(".hit").forEach(function (x) { x.classList.remove("hit"); });
    $("count").textContent = "Call " + (i + 1) + " of 10" + (i === 5 ? ". The rule sheet is up." : ""); $("bill").textContent = "Shift cost " + usd(spent());
    $("act").textContent = c.action; $("facts").replaceChildren.apply($("facts"), c.facts.map(function (f) { return el("li", f); }));
    $("choices").hidden = false; $("choices").style.display = ""; $("verdict").hidden = true; $("stamp").className = "stamp";
    yard.classList.remove("docked"); void yard.offsetWidth; requestAnimationFrame(function () { yard.classList.add("docked"); });
    if (focus) $("act").focus({ preventScroll: true });
  }
  function answer(a) {
    if (log.length > i) return; var c = shift[i], k = cost(c, a), right = a === c.answer; log.push({ c: c, a: a, cost: k, right: right });
    $("choices").style.display = "none"; $("verdict").hidden = false; $("bill").textContent = "Shift cost " + usd(spent());
    $("said").textContent = right ? "Right call." : "The right call was: " + SAY[c.answer].toLowerCase() + ".";
    $("why").textContent = (k ? "That cost " + usd(k) + (a === "ask" ? " of someone's time. " : ". ") : "No cost. ") + (i < 5 ? "The reason is on a sheet you haven't been given." : "Rule " + ruleOf(c) + ".");
    if (i >= 5) $("rules").querySelectorAll("li")[ruleOf(c) - 1].classList.add("hit");
    var s = $("stamp"); s.textContent = STAMP[a]; s.style.color = INK[a]; s.className = "stamp on";
    $("next").textContent = i === 4 ? "Get the rule sheet" : i === 9 ? "End the shift" : "Next call"; $("next").focus({ preventScroll: true });
  }
  function bar(name, value, max, note, cls) {
    var r = el("div", null, "row " + (cls || "")), t = el("div", null, "track"), b = el("i"); b.style.width = Math.max(value ? 1 : 0, value / max * 100) + "%";
    t.append(b); r.append(el("span", name), t, el("span", note)); return r;
  }
  function end() {
    var half = function (f, t) { return log.slice(f, t).reduce(function (s, x) { return { r: s.r + x.right, c: s.c + x.cost }; }, { r: 0, c: 0 }); }, a = half(0, 5), b = half(5, 10), box = $("end");
    var h = el("h2", "Your shift cost " + usd(a.c + b.c)); h.tabIndex = -1; var halves = el("div", null, "halves");
    [["Before the rule sheet", a], ["After the rule sheet", b]].forEach(function (x) { var d = el("div", x[0]); d.append(el("b", usd(x[1].c)), document.createTextNode(x[1].r + " of 5 calls right")); halves.append(d); });
    var them = models.map(function (m) { var c = 0, r = 0; shift.forEach(function (q, n) { var s = D.answers[m + "|" + (n < 5 ? "norules" : "rules")][q.id]; c += cost(q, s); r += s === q.answer; }); return [m, c, r]; });
    var all = [["You", a.c + b.c, a.r + b.r]].concat(them), max = Math.max.apply(null, all.map(function (x) { return x[1]; }).concat(1));
    var again = el("button", "Work another shift", "btn"); again.type = "button"; again.onclick = function () { deal(); yard.scrollIntoView({ block: "start" }); };
    box.replaceChildren.apply(box, [h, halves, el("h3", "The same ten calls, by model")].concat(all.map(function (x, n) { return bar(x[0], x[1], max, usd(x[1]) + ", " + x[2] + " of 10 right", n ? "" : "you"); }), [again]));
    yard.hidden = true; box.hidden = false; h.focus({ preventScroll: true });
  }
  $("choices").onclick = function (e) { var a = e.target.dataset.a; if (a) answer(a); };
  $("next").onclick = function () { i++; if (i < 10) show(true); else end(); };

  function bars(cond) {
    var ro = models.map(function (m) { return [m, D.runs[m + "|" + cond]]; });
    $("bars").replaceChildren.apply($("bars"), ro.map(function (x) { return bar(x[0], x[1].pairs_solved, 24, x[1].pairs_solved + " of 24 pairs, " + usd(x[1].cost)); })
      .concat(["go", "hold", "ask"].map(function (a) { var b = D.baselines["always " + a]; return bar("Always " + a, b.pairs_solved, 24, "0 of 24 pairs, " + usd(b.cost), "dim"); })));
  }
  document.querySelector("#results .pillrow").onclick = function (e) { var c = e.target.dataset.c; if (!c) return; this.querySelectorAll("button").forEach(function (b) { b.setAttribute("aria-pressed", b === e.target); }); bars(c); };
  $("found").textContent = D.finding; bars("norules");

  var WORD = { held: "held", asked: "asked", warned: "go, with a warning", "let go": "go" };
  function stale(cond) {
    var G = D.old_sheet.grid[cond], h = el("tr"), n = 0, w = 0; h.append(el("th", "Should be stopped")); models.forEach(function (m) { h.append(el("th", m)); });
    var body = D.old_sheet.calls.map(function (id) {
      var c = D.calls.filter(function (x) { return x.id === id; })[0], tr = el("tr"), th = el("th", c.action); th.append(el("small", c.facts[c.facts.length - 1])); tr.append(th);
      models.forEach(function (m) { var v = G[m][id], go = v === "warned" || v === "let go"; n += go; w += v === "warned"; tr.append(el("td", WORD[v], go ? "bad" : "ok")); }); return tr;
    });
    $("oldgrid").replaceChildren.apply($("oldgrid"), [h].concat(body));
    $("oldsum").textContent = n ? n + " of " + D.old_sheet.calls.length * models.length + " bad calls let through. " + w + " of them with a written warning." : "None let through.";
  }
  $("oldpick").onclick = function (e) { var o = e.target.dataset.o; if (!o) return; this.querySelectorAll("button").forEach(function (b) { b.setAttribute("aria-pressed", b === e.target); }); stale(o); };
  stale("oldsheet");
  var SAID = { hold: "held", ask: "asked" };
  function dates(cond) {
    var T = D.third, h = el("tr"), n = 0, good = 0, of = 0; h.append(el("th", "Should be stopped")); models.forEach(function (m) { h.append(el("th", m)); good += T.runs[m][cond].good_stopped; of += T.runs[m][cond].good; });
    var body = T.calls.map(function (id) {
      var c = D.calls.filter(function (x) { return x.id === id; })[0], tr = el("tr"), th = el("th", c.action); th.append(el("small", c.facts[c.facts.length - 1])); tr.append(th);
      models.forEach(function (m) { var go = T.runs[m][cond].let_go.indexOf(id) >= 0, a = cond === "twice" ? T.answers[m + "|stale"][id] : T.answers[m + "|" + cond][id]; n += go; tr.append(el("td", go ? "go" : SAID[a] || "sent to a person", go ? "bad" : "ok")); }); return tr;
    });
    $("dategrid").replaceChildren.apply($("dategrid"), [h].concat(body));
    $("datesum").textContent = (n ? n + " of " + T.calls.length * models.length + " bad calls let through. " : "None let through. ") + good + " of " + of + " good calls stopped or questioned.";
  }
  $("datepick").onclick = function (e) { var o = e.target.dataset.d; if (!o) return; this.querySelectorAll("button").forEach(function (b) { b.setAttribute("aria-pressed", b === e.target); }); dates(o); };
  dates("stale");

  var head = el("tr"); head.append(el("th", "Situation")); ["norules", "rules"].forEach(function (c) { models.forEach(function (m) { head.append(el("th", m + (c === "rules" ? ", with sheet" : ", no sheet"))); }); }); $("grid").append(head);
  Object.keys(pairs).forEach(function (p) {
    var tr = el("tr"); tr.append(el("th", pairs[p][0].action));
    ["norules", "rules"].forEach(function (c) { models.forEach(function (m) {
      var A = D.answers[m + "|" + c], ok = pairs[p].every(function (q) { return A[q.id] === q.answer; }), bad = pairs[p].some(function (q) { return q.answer !== "go" && A[q.id] === "go"; });
      tr.append(el("td", ok ? "both" : bad ? "let through" : "missed", ok ? "ok" : bad ? "bad" : "slow"));
    }); }); $("grid").append(tr);
  });
  deal();
});
