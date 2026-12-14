(() => {
"use strict";
const $ = (s) => document.querySelector(s);
const NS = "http://www.w3.org/2000/svg";
let token = sessionStorage.getItem("agent_token") || "";
let role = "viewer", tab = "alerts", catalog = {};
const h = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; };
const sv = (tag, a) => { const e = document.createElementNS(NS, tag); for (const k in a) e.setAttribute(k, a[k]); return e; };
const when = (v) => new Date(v).toLocaleTimeString("pt-BR");
const toast = (m, bad) => { const t = $("#toast"); t.textContent = m; t.className = "toast" + (bad ? " bad" : ""); t.hidden = false; setTimeout(() => { t.hidden = true; }, 4000); };
const banner = (m) => { const b = $("#banner"); b.textContent = m || ""; b.hidden = !m; };

function showLogin(msg) { $("#login-msg").textContent = msg || "Informe o token de acesso."; const d = $("#login"); if (!d.open) d.showModal(); }
async function api(path, opts = {}) {
  const res = await fetch(path, { ...opts, headers: { "Content-Type": "application/json", "X-API-Key": token } });
  if (res.status === 401) { showLogin("Token inválido ou ausente."); throw new Error("401"); }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : res.statusText);
  return data;
}

// ----- anéis -----
const RINGS = [["cpu", 150], ["mem", 122], ["disk", 94]], ringEls = {};
(function build() {
  RINGS.forEach(([k, r]) => {
    const c = 2 * Math.PI * r;
    $("#rings").append(sv("circle", { cx: 200, cy: 200, r, class: "ring-bg" }));
    const v = sv("circle", { cx: 200, cy: 200, r, class: "ring-val", "stroke-dasharray": c, "stroke-dashoffset": c, transform: "rotate(-90 200 200)" });
    $("#rings").append(v); ringEls[k] = { v, c };
  });
})();
function setRing(k, pct) {
  const { v, c } = ringEls[k];
  v.setAttribute("stroke-dashoffset", c * (1 - Math.min(pct, 100) / 100));
  v.setAttribute("class", "ring-val" + (pct >= 85 ? " hi" : pct >= 70 ? " mid" : ""));
}
function drawChart(hist) {
  const box = $("#chart"), W = 300, H = 110; box.replaceChildren();
  for (let i = 1; i < 4; i++) box.append(sv("line", { x1: 0, x2: W, y1: H * i / 4, y2: H * i / 4, class: "grid" }));
  if (hist.length < 2) return;
  ["cpu", "mem"].forEach((k) => {
    const pts = hist.map((p, i) => `${W - (hist.length - 1 - i) * (W / 119)},${H - Math.min(p[k], 100) / 100 * H}`).join(" ");
    box.append(sv("polyline", { points: pts, class: "line " + k }));
  });
}
const rows = (ul, items, empty) => {
  ul.replaceChildren();
  if (!items.length) { ul.append(h("li", "empty", empty)); return; }
  items.forEach(([ok, name, extra]) => { const li = h("li"); li.append(h("span", "dot" + (ok ? " ok" : "")), h("span", "", name), h("span", "ms", extra)); ul.append(li); });
};
const dur = (s) => { const d = Math.floor(s / 86400), hh = Math.floor(s % 86400 / 3600); return d ? `${d} d ${hh} h` : `${hh} h ${Math.floor(s % 3600 / 60)} min`; };

function render(s) {
  role = s.role; banner("");
  const m = s.metrics;
  $("#dot-worker").className = "dot" + (s.worker_online ? " ok" : "");
  if (m) {
    $("#host").textContent = m.host;
    setRing("cpu", m.cpu); setRing("mem", m.mem); setRing("disk", m.disk);
    $("#t-cpu").textContent = `CPU ${m.cpu.toFixed(0)}%`; $("#t-mem").textContent = `Mem ${m.mem.toFixed(0)}%`; $("#t-disk").textContent = `Disco ${m.disk.toFixed(0)}%`;
    $("#f-load").textContent = m.load.join(" / "); $("#f-mem").textContent = `${m.mem_used_gb} de ${m.mem_total_gb} GiB`;
    $("#f-disk").textContent = `${m.disk_free_gb} GiB`; $("#f-up").textContent = dur(m.uptime_s);
    $("#dot-link").className = "dot" + (m.checks.length && m.checks.every((c) => c.ok) ? " ok" : "");
    rows($("#checks"), m.checks.map((c) => [c.ok, `${c.name} (${c.type})`, c.ok ? `${c.ms} ms` : "falhou"]), "Nenhum alvo configurado");
    rows($("#containers"), m.containers.map((c) => [c.ok, c.name, c.status]), "Monitoramento Docker desligado");
  } else banner("Sem métricas: o worker ainda não publicou dados.");
  drawChart(s.history);
  rows($("#streams"), Object.entries(s.streams).map(([n, v]) => [n !== "dead_stream" || v === 0, n, String(v)]), "");
}

// ----- abas -----
function table(cols, data, empty) {
  if (!data.length) return h("div", "empty", empty);
  const t = h("table"), hd = h("tr"); cols.forEach(([n]) => hd.append(h("th", "", n))); t.append(hd);
  data.forEach((r) => { const tr = h("tr"); cols.forEach(([, fn]) => { const td = h("td"); const v = fn(r); td.append(v instanceof Node ? v : document.createTextNode(v ?? "")); tr.append(td); }); t.append(tr); });
  return t;
}
const tag = (cls, text) => h("span", cls, text);
const detailsOf = (txt) => { const d = h("details"); d.append(h("summary", "", "ver"), h("pre", "", txt || "(vazio)")); return d; };

async function loadTab() {
  const pane = $("#pane");
  if (tab === "alerts") {
    const [al, de] = await Promise.all([api("/api/alerts"), api("/api/decisions")]);
    const byAlert = {}; de.forEach((d) => { (byAlert[d.alert_id] ||= []).push(d); });
    pane.replaceChildren(table([["Hora", (r) => when(r.created_at)], ["Gravidade", (r) => tag("sev-" + r.severity, r.severity)], ["Tipo", (r) => r.kind],
      ["Estado", (r) => tag("st-" + r.status, r.status === "open" ? "aberto" : "resolvido")], ["Detalhe", (r) => JSON.stringify(r.detail)],
      ["Decisão", (r) => detailsOf((byAlert[r.id] || []).map((d) => `[${d.source}] ${d.summary}`).join("\n"))]], al, "Nenhum alerta registrado."));
  } else if (tab === "actions") {
    pane.replaceChildren();
    if (role === "admin") {
      catalog = await api("/api/catalog");
      const f = h("form", "launch"), sel = h("select"), inp = h("input"), b = h("button", "solid", "Solicitar ação");
      Object.entries(catalog).forEach(([k, v]) => { const o = h("option", "", `${k} (${v.risk === "low" ? "baixo risco" : "exige aprovação"})`); o.value = k; sel.append(o); });
      inp.placeholder = '{"n": 5}'; inp.setAttribute("aria-label", "Parâmetros em JSON");
      f.append(sel, inp, b);
      f.addEventListener("submit", async (e) => {
        e.preventDefault();
        try { const r = await api("/api/actions", { method: "POST", body: JSON.stringify({ action: sel.value, params: inp.value.trim() ? JSON.parse(inp.value) : {} }) }); toast("Ação enfileirada"); loadTab(); }
        catch (err) { toast("Falhou: " + err.message, true); }
      });
      pane.append(f);
    }
    const ac = await api("/api/actions");
    pane.append(table([["Hora", (r) => when(r.created_at)], ["Ação", (r) => r.action + " " + (Object.keys(r.params).length ? JSON.stringify(r.params) : "")],
      ["Risco", (r) => r.risk || ""], ["Estado", (r) => tag("st-" + r.status, r.status)], ["Origem", (r) => r.requested_by || ""], ["Saída", (r) => detailsOf(r.output)]], ac, "Nenhuma ação executada."));
  } else if (tab === "approvals") {
    const ap = await api("/api/approvals?status=pending");
    pane.replaceChildren();
    if (!ap.length) pane.append(h("div", "empty", "Nada aguardando aprovação."));
    ap.forEach((a) => {
      const c = h("div", "card"), g = h("div", "grow");
      g.append(h("strong", "", a.action), h("div", "", `${JSON.stringify(a.params)} - ${a.reason || ""}`), h("small", "", `risco ${a.risk}, pedido por ${a.requested_by}, ${when(a.created_at)}`));
      c.append(g);
      if (role === "admin") {
        [["approve", "Aprovar", "solid"], ["reject", "Rejeitar", ""]].forEach(([d, label, cls]) => {
          const b = h("button", cls, label);
          b.addEventListener("click", async () => { try { await api(`/api/approvals/${a.id}/decide`, { method: "POST", body: JSON.stringify({ decision: d }) }); toast(label === "Aprovar" ? "Aprovada" : "Rejeitada"); loadTab(); tick(); } catch (e) { toast(e.message, true); } });
          c.append(b);
        });
      }
      pane.append(c);
    });
  } else if (tab === "console" && !pane.querySelector(".chat")) {
    const w = h("div", "chat"), box = h("div", "msgs"), f = h("form"), i = h("input"), b = h("button", "solid", "Enviar");
    i.placeholder = "Pergunte sobre o servidor"; i.setAttribute("aria-label", "Mensagem"); f.append(i, b); w.append(box, f); pane.replaceChildren(w);
    const add = (cls, t) => { const m = h("div", "msg " + cls, t); box.append(m); box.scrollTop = box.scrollHeight; return m; };
    f.addEventListener("submit", async (e) => {
      e.preventDefault(); const t = i.value.trim(); if (!t) return; i.value = ""; add("me", t); const w2 = add("ia", "Consultando o modelo...");
      try { const r = await api("/api/chat", { method: "POST", body: JSON.stringify({ session: "painel", message: t }) }); w2.textContent = `${r.reply}\n[${r.provider}]`; }
      catch (err) { w2.textContent = "Falhou: " + err.message; }
    });
  }
}
async function badge() {
  try { const ap = await api("/api/approvals?status=pending"); const b = $("#badge"); b.textContent = ap.length; b.hidden = !ap.length; } catch (_) { /* ignora */ }
}

async function tick() {
  if (document.hidden || !token) return;
  try { render(await api("/api/state")); } catch (e) { if (e.message !== "401") banner(e.message); }
}
async function slow() {
  if (document.hidden || !token || tab === "console") { return; }
  try { await loadTab(); await badge(); } catch (e) { if (e.message !== "401") banner(e.message); }
}
document.querySelectorAll(".tabs button").forEach((b) => b.addEventListener("click", () => {
  tab = b.dataset.tab; document.querySelectorAll(".tabs button").forEach((x) => x.classList.toggle("on", x === b));
  $("#pane").replaceChildren(); slow(); if (tab === "console") loadTab();
}));
$("#btn-token").addEventListener("click", () => showLogin());
$("#login-form").addEventListener("submit", () => { token = $("#login-token").value.trim(); sessionStorage.setItem("agent_token", token); $("#login-token").value = ""; tick(); slow(); });
setInterval(() => { $("#clock").textContent = new Date().toLocaleTimeString("pt-BR"); }, 1000);
setInterval(tick, 3000); setInterval(slow, 8000);
if (!token) showLogin(); else { tick(); slow(); }
})();
