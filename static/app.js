// МурСтанція — односторінковий мобільний інтерфейс (без фреймворків)
const S = { token: null, user: null, tab: "stations", station: null, portions: 1, sort: "hungry", busy: false };
try { S.token = localStorage.getItem("ms_token"); } catch (e) { /* storage недоступне */ }

const $app = document.getElementById("app");
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const uah = (kop) => (kop / 100).toLocaleString("uk-UA", { minimumFractionDigits: 0, maximumFractionDigits: 2 }) + " грн";

function ago(isoStr) {
  if (!isoStr) return "ще не годували";
  const min = Math.round((Date.now() - new Date(isoStr).getTime()) / 60000);
  if (min < 1) return "щойно";
  if (min < 60) return `${min} хв тому`;
  const h = Math.round(min / 60);
  if (h < 24) return `${h} год тому`;
  return `${Math.round(h / 24)} дн тому`;
}

function toast(msg, bad = false) {
  const t = document.getElementById("toast");
  t.textContent = msg; t.className = "toast show" + (bad ? " bad" : "");
  clearTimeout(toast._t); toast._t = setTimeout(() => (t.className = "toast"), 3200);
}

async function api(path, opts = {}) {
  const res = await fetch(path, {
    method: opts.method || "GET",
    headers: { "Content-Type": "application/json", ...(S.token ? { Authorization: "Bearer " + S.token } : {}) },
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (res.status === 401 && path !== "/api/auth/login") { setToken(null); render(); }
  if (!res.ok) throw new Error(data.message || (data.detail ? "Перевірте введені дані" : "Помилка сервера"));
  return data;
}

function setToken(t) {
  S.token = t;
  try { t ? localStorage.setItem("ms_token", t) : localStorage.removeItem("ms_token"); } catch (e) {}
  if (!t) S.user = null;
}

// ---------------- Екрани ----------------
function authView(mode = "login") {
  $app.innerHTML = `
    <main>
      <div class="hero">
        <img src="/static/icon.svg" width="72" height="72" alt="">
        <h1>МурСтанція</h1>
        <div class="muted">Годуйте безпритульних котів з телефона — і бачте, як вони їдять</div>
      </div>
      <div class="seg"><button data-m="login" class="${mode === "login" ? "on" : ""}">Вхід</button><button data-m="register" class="${mode === "register" ? "on" : ""}">Реєстрація</button></div>
      <form id="authForm" class="card" novalidate>
        ${mode === "register" ? `<label>Ім'я</label><input name="name" autocomplete="name" placeholder="Як до вас звертатися">` : ""}
        <label>Email</label><input name="email" type="email" autocomplete="email" placeholder="you@example.com">
        <label>Пароль</label><input name="password" type="password" autocomplete="${mode === "login" ? "current-password" : "new-password"}" placeholder="${mode === "register" ? "Щонайменше 8 символів" : "Пароль"}">
        <div class="err" id="authErr"></div>
        <button class="btn" type="submit">${mode === "login" ? "Увійти" : "Створити акаунт"}</button>
      </form>
      <div class="demo">Демо-доступ волонтера: <b>volunteer@murstation.demo</b> / <b>volunteer123</b></div>
    </main>`;
  $app.querySelectorAll(".seg button").forEach((b) => (b.onclick = () => authView(b.dataset.m)));
  document.getElementById("authForm").onsubmit = async (e) => {
    e.preventDefault();
    const f = Object.fromEntries(new FormData(e.target));
    const err = document.getElementById("authErr");
    err.textContent = "";
    try {
      const data = await api(mode === "login" ? "/api/auth/login" : "/api/auth/register", { method: "POST", body: f });
      setToken(data.token); S.user = data.user; S.tab = "stations"; render();
      if (mode === "register") toast("Акаунт створено! Поповніть гаманець, щоб нагодувати котів");
    } catch (ex) { err.textContent = ex.message; }
  };
}

function shell(title, body, { back = false, showBalance = true } = {}) {
  const tabs = [["stations", "🏠", "Станції"], ["history", "🕘", "Історія"], ["wallet", "👛", "Гаманець"]];
  if (S.user.role === "volunteer") tabs.push(["volunteer", "🧰", "Волонтер"]);
  tabs.push(["profile", "👤", "Профіль"]);
  $app.innerHTML = `
    <header class="top">
      ${back ? `<button class="back" id="back" aria-label="Назад">‹</button>` : ""}
      <h1>${title}</h1>
      ${showBalance ? `<span class="balance-chip">${uah(S.user.balance)}</span>` : ""}
    </header>
    <main>${body}</main>
    <nav class="tabs">${tabs.map(([k, ic, n]) => `<button data-t="${k}" class="${S.tab === k && !S.station ? "on" : ""}"><span class="ic">${ic}</span>${n}</button>`).join("")}</nav>`;
  $app.querySelectorAll("nav.tabs button").forEach((b) => (b.onclick = () => { S.tab = b.dataset.t; S.station = null; render(); }));
  if (back) document.getElementById("back").onclick = () => { S.station = null; render(); };
}

function foodBar(s) {
  const cls = s.food_percent === 0 ? "empty" : s.food_percent < 20 ? "low" : "";
  return `<div class="bar ${cls}"><span style="width:${Math.max(s.food_percent, 2)}%"></span></div>`;
}

function stationBadges(s) {
  if (!s.is_online) return `<span class="badge grey">Офлайн</span>`;
  if (s.portions_left === 0) return `<span class="badge red">Корм закінчився</span>`;
  if (s.food_percent < 20) return `<span class="badge amber">Мало корму</span>`;
  return `<span class="badge">Онлайн</span>`;
}

async function stationsView() {
  const list = await api("/api/stations?sort=" + S.sort);
  shell("Станції", `
    <div class="seg"><button data-s="hungry" class="${S.sort === "hungry" ? "on" : ""}">Найдовше не годували</button><button data-s="name" class="${S.sort === "name" ? "on" : ""}">За назвою</button></div>
    ${list.map((s) => `
      <div class="card station-card" data-id="${s.id}">
        <div class="row between"><div class="title">${esc(s.name)}</div>${stationBadges(s)}</div>
        <div class="muted small">${esc(s.address)}</div>
        ${foodBar(s)}
        <div class="row between small"><span>Корм: <b>${s.food_percent}%</b></span><span class="muted">Годували: ${ago(s.last_fed_at)}</span></div>
        <div class="row between"><div class="cats">${s.cats.map((c) => `<span class="cat-dot" title="${esc(c.nickname)}" style="background:${esc(c.color)}"></span>`).join("")}</div>
        <span class="small muted">${s.cats.map((c) => esc(c.nickname)).join(", ")}</span></div>
      </div>`).join("")}`);
  $app.querySelectorAll(".seg button").forEach((b) => (b.onclick = () => { S.sort = b.dataset.s; render(); }));
  $app.querySelectorAll(".station-card").forEach((c) => (c.onclick = () => { S.station = +c.dataset.id; S.portions = 1; render(); }));
}

function catSvg(c, x, y, scale, cls = "") {
  // позиція — на зовнішній групі; CSS-анімація (transform) — лише на внутрішній,
  // інакше CSS transform перезаписує SVG-атрибут transform і кіт «стрибає» в кут кадру
  return `<g transform="translate(${x} ${y}) scale(${scale})"><g class="${cls}">
    <path d="M38 6 Q58 -6 54 18" stroke="${c.color}" stroke-width="7" fill="none" stroke-linecap="round"/>
    <ellipse cx="22" cy="18" rx="26" ry="15" fill="${c.color}"/>
    <circle cx="-4" cy="6" r="13" fill="${c.color}"/>
    <path d="M-14 -2 L-12 -16 L-4 -6 Z M2 -6 L6 -16 L8 -2 Z" fill="${c.color}"/>
    <circle cx="-9" cy="5" r="1.8" fill="#9FE870"/><circle cx="0" cy="5" r="1.8" fill="#9FE870"/>
  </g></g>`;
}

function cameraScene(s, feeding = false) {
  const cats = s.cats.slice(0, 2);
  const cat1 = cats[0] ? catSvg(cats[0], feeding ? 150 : 230, feeding ? 128 : 150, 1.1, feeding ? "eating" : "") : "";
  const cat2 = cats[1] ? catSvg(cats[1], 330, 158, 0.9) : "";
  const kibble = feeding ? [0, 1, 2, 3, 4, 5].map((i) => `<circle class="kibble" style="animation-delay:${i * 0.12}s" cx="${118 + i * 6}" cy="${164 - (i % 2) * 3}" r="3.2" fill="#B5702E"/>`).join("") : "";
  return `
    <svg viewBox="0 0 400 250" role="img" aria-label="Емуляція камери станції">
      <rect width="400" height="250" fill="#2A3346"/>
      <rect y="175" width="400" height="75" fill="#3B4458"/>
      <rect x="20" y="60" width="140" height="115" rx="6" fill="#5C4A3A"/>
      <path d="M10 66 L90 20 L170 66 Z" fill="#7A5C44"/>
      <rect x="62" y="112" width="56" height="63" rx="28" fill="#1A1F2B"/>
      <rect x="100" y="70" width="42" height="34" rx="4" fill="#8FA3BF" opacity=".55"/>
      <rect x="108" y="40" width="12" height="16" rx="3" fill="#222"/><circle cx="114" cy="48" r="3" fill="#FF4D4D"/>
      <ellipse cx="132" cy="176" rx="30" ry="8" fill="#C9CED8"/><ellipse cx="132" cy="173" rx="24" ry="5" fill="#9AA2B1"/>
      ${kibble}${cat1}${cat2}
      <text x="132" y="200" fill="#C9CED8" font-size="10" text-anchor="middle" font-family="sans-serif">дозатор</text>
    </svg>
    <div class="cam-badge"><i></i>LIVE</div>
    <div class="cam-time" id="camTime"></div>
    <div class="cam-note">Демо-режим: камера емульована</div>
    ${s.is_online ? "" : `<div class="cam-off">Камера недоступна</div>`}`;
}

let camTimer;
async function stationView(feeding = false) {
  const s = await api("/api/stations/" + S.station);
  const price = s.portion_price;
  const blocked = !s.is_online || s.portions_left === 0;
  shell(esc(s.name), `
    <div class="camera" id="cam">${cameraScene(s, feeding)}</div>
    <div class="card">
      <div class="row between"><span class="title">Корм у бункері</span>${stationBadges(s)}</div>
      ${foodBar(s)}
      <div class="row between small"><span><b>${s.food_percent}%</b> · ще ${s.portions_left} порц.</span><span class="muted">Сьогодні: ${s.feedings_today}/${s.daily_limit}</span></div>
      <div class="small muted" style="margin-top:6px">Останнє годування: ${ago(s.last_fed_at)}</div>
    </div>
    <div class="card">
      <div class="title">Скільки порцій?</div>
      <div class="portions">${[1, 2, 3].map((n) => `<button data-p="${n}" class="${S.portions === n ? "on" : ""}">${n} порц.<small>${uah(price * n)}</small></button>`).join("")}</div>
      <button class="btn orange" id="feedBtn" ${blocked ? "disabled" : ""}>🐾 Нагодувати за ${uah(price * S.portions)}</button>
      <div class="small muted" style="margin-top:8px;text-align:center">На балансі: ${uah(S.user.balance)}</div>
    </div>
    <div class="card"><div class="title">Хто тут живе</div>
      ${s.cats.map((c) => `<div class="list-item"><div class="row"><span class="cat-dot" style="background:${esc(c.color)};margin:0"></span><div><b>${esc(c.nickname)}</b><div class="small muted">${esc(c.description)}</div></div></div>${c.is_sterilized ? '<span class="badge">стерилізов.</span>' : ""}</div>`).join("")}
    </div>`, { back: true });
  $app.querySelectorAll(".portions button").forEach((b) => (b.onclick = () => { S.portions = +b.dataset.p; render(); }));
  document.getElementById("feedBtn").onclick = feedNow;
  clearInterval(camTimer);
  const tick = () => { const el = document.getElementById("camTime"); if (el) el.textContent = new Date().toLocaleTimeString("uk-UA"); };
  tick(); camTimer = setInterval(tick, 1000);
}

async function feedNow() {
  if (S.busy) return;           // захист від подвійного натискання
  S.busy = true;
  const btn = document.getElementById("feedBtn");
  btn.dataset.label = btn.textContent;
  btn.disabled = true; btn.textContent = "Видаємо корм…";
  try {
    const r = await api(`/api/stations/${S.station}/feed`, { method: "POST", body: { portions: S.portions } });
    S.user = r.user;
    await stationView(true);
    toast(`Кота нагодовано! Списано ${uah(r.charged)} 🐟`);
  } catch (e) {
    toast(e.message, true);
    btn.disabled = false; btn.textContent = btn.dataset.label;
  } finally { S.busy = false; }
}

async function historyView() {
  const list = await api("/api/history");
  shell("Історія годувань", list.length ? `<div class="card">${list.map((h) => `
      <div class="list-item"><div><b>${esc(h.station_name)}</b><div class="small muted">${new Date(h.created_at).toLocaleString("uk-UA")} · ${h.portions} порц.</div></div><b>${uah(h.charged)}</b></div>`).join("")}</div>`
    : `<div class="card muted">Ви ще нікого не годували. Оберіть станцію на вкладці «Станції» 🐾</div>`);
}

async function walletView() {
  S.user = await api("/api/me");
  shell("Гаманець", `
    <div class="card"><div class="muted small">Баланс</div><div class="big">${uah(S.user.balance)}</div>
      <div class="chips">${[50, 100, 200].map((a) => `<button class="btn ghost" data-a="${a}">+${a} грн</button>`).join("")}</div>
      <div class="small muted">Тестове поповнення: у прототипі гроші не списуються з реальної картки.</div></div>`, { showBalance: false });
  $app.querySelectorAll("[data-a]").forEach((b) => (b.onclick = async () => {
    try { S.user = await api("/api/wallet/top-up", { method: "POST", body: { amount_uah: +b.dataset.a } }); toast("Баланс поповнено на " + b.dataset.a + " грн"); walletView(); }
    catch (e) { toast(e.message, true); }
  }));
}

async function volunteerView() {
  const [notes, stations, log] = await Promise.all([api("/api/volunteer/notifications"), api("/api/stations?sort=name"), api("/api/volunteer/maintenance")]);
  shell("Кабінет волонтера", `
    <div class="card"><div class="title">Сповіщення (${notes.length})</div>
      ${notes.length ? notes.map((n) => `<div class="list-item"><span>⚠️ ${esc(n.message)}</span></div>`).join("") : `<div class="muted small" style="margin-top:6px">Усі станції заповнені 👍</div>`}</div>
    ${stations.map((s) => `<div class="card"><div class="row between"><div class="title">${esc(s.name)}</div>${stationBadges(s)}</div>${foodBar(s)}
      <div class="row between"><span class="small">Корм: <b>${s.food_percent}%</b></span>
      <button class="btn ghost" style="width:auto;padding:8px 14px" data-r="${s.id}" ${s.food_percent === 100 ? "disabled" : ""}>Досипано</button></div></div>`).join("")}
    <div class="card"><div class="title">Журнал обслуговування</div>${log.length ? log.map((m) => `<div class="list-item small"><span>${esc(m.station_name)}</span><span class="muted">+${m.food_added_g} г · ${ago(m.created_at)}</span></div>`).join("") : `<div class="muted small">Записів ще немає</div>`}</div>`);
  $app.querySelectorAll("[data-r]").forEach((b) => (b.onclick = async () => {
    b.disabled = true;
    try { await api(`/api/volunteer/stations/${b.dataset.r}/refill`, { method: "POST", body: { comment: "" } }); toast("Станцію заповнено, сповіщення закрито"); volunteerView(); }
    catch (e) { toast(e.message, true); b.disabled = false; }
  }));
}

function profileView() {
  shell("Профіль", `
    <div class="card"><div class="title">${esc(S.user.name)}</div><div class="muted">${esc(S.user.email)}</div>
      <div class="small" style="margin-top:8px">Роль: ${S.user.role === "volunteer" ? "волонтер" : "донатор"}</div></div>
    <button class="btn ghost" id="logout">Вийти</button>`);
  document.getElementById("logout").onclick = async () => { await api("/api/auth/logout", { method: "POST" }).catch(() => {}); setToken(null); render(); };
}

async function render() {
  clearInterval(camTimer);
  if (!S.token) return authView();
  try {
    if (!S.user) S.user = await api("/api/me");
    if (!S.token) return;
    if (S.station) return await stationView();
    await ({ stations: stationsView, history: historyView, wallet: walletView, volunteer: volunteerView, profile: profileView })[S.tab]();
  } catch (e) { if (S.token) toast(e.message, true); }
}

render();
