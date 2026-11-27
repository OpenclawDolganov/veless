/* Смоук UI этапа D: помощник прораба, автосохранение погоды, дельта-кэш
 * справочников, лента статусов отчёта, график динамики на дашборде.
 * Запуск: cd e2e && BASE=http://127.0.0.1:8000 node stage-d.mjs
 * (бэкенд с DEMO_DATA=1; создаёт и отключает временного прораба sdui*)
 */
import puppeteer from 'puppeteer';
import path from 'node:path';
import fs from 'node:fs';

const ROOT = path.resolve(import.meta.dirname, '..');
const BASE = process.env.BASE || 'http://127.0.0.1:8000';
const SHOTS = path.join(ROOT, 'docs/screenshots');
fs.mkdirSync(SHOTS, { recursive: true });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const log = (...a) => console.log(...a);
let exitCode = 0;
let checks = 0;
const fail = (m) => { exitCode = 1; checks++; log(`  ✗ ${m}`); };
const ok = (m) => { checks++; log(`  ✓ ${m}`); };

async function api(p, { token, method = 'GET', body } = {}) {
  const res = await fetch(BASE + p, {
    method,
    headers: {
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(body ? { 'Content-Type': 'application/json' } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
  });
  const ct = res.headers.get('content-type') || '';
  return { status: res.status, json: ct.includes('json') ? await res.json() : null };
}

/* --- подготовка: админ + временный прораб --- */
const admin = await api('/api/auth/login', { method: 'POST', body: { username: 'admin', password: 'demo123' } });
if (admin.status !== 200) { log('admin не вошёл:', admin.status); process.exit(2); }
const at = admin.json.access_token;
const suffix = Date.now().toString(36);
const uname = `sdui${suffix}`;
const created = await api('/api/users', {
  token: at, method: 'POST',
  body: { username: uname, password: 'flow123', full_name: `Смоук D ${suffix}`, role: 'foreman' },
});
if (created.status !== 201) { log('не удалось создать прораба:', created.status); process.exit(2); }
const ui = created.json;
const uiLogin = await api('/api/auth/login', { method: 'POST', body: { username: uname, password: 'flow123' } });
if (uiLogin.status !== 200) { log('прораб не вошёл:', uiLogin.status); process.exit(2); }
const uiToken = uiLogin.json.access_token;
const uiUser = uiLogin.json.user;
log(`=== подготовлен ${uiUser.username} (id ${uiUser.id}) ===`);

/* --- браузер --- */
let browser = null;
let page = null;
for (let a = 1; a <= 4 && !page; a++) {
  try {
    browser = await puppeteer.launch({
      headless: 'shell', timeout: 120000, protocolTimeout: 120000,
      args: ['--no-sandbox', '--no-zygote', '--single-process', '--disable-dev-shm-usage', '--disable-gpu', '--lang=ru-RU', '--js-flags=--jitless'],
    });
    page = await browser.newPage();
  } catch (e) {
    log(`запуск (${a}): ${String(e).slice(0, 80)}`);
    try { await browser?.close(); } catch { /* noop */ }
    browser = null; page = null;
    await sleep(3000);
  }
}
if (!page) { log('БРАУЗЕР НЕДОСТУПЕН'); process.exit(2); }
await page.setViewport({ width: 1440, height: 950 });
page.setDefaultTimeout(60000);
page.setDefaultNavigationTimeout(60000);
page.on('dialog', (d) => d.accept().catch(() => {}));
const errors = [];
page.on('pageerror', (e) => errors.push(String(e).slice(0, 200)));
page.on('response', (r) => { if (r.url().includes('/api/') && r.status() >= 500) errors.push(`API ${r.status()} ${r.url().replace(BASE, '')}`); });

const setToken = (t, u) => page.evaluate((tk, usr) => {
  localStorage.setItem('veles_token', tk);
  localStorage.setItem('veles_user', JSON.stringify(usr));
}, t, u);
const bodyText = () => page.evaluate(() => document.body.innerText.replace(/\s+/g, ' '));
const shot = (name) => page.screenshot({ path: path.join(SHOTS, name), fullPage: true })
  .then(() => ok(`скриншот ${name}`)).catch((e) => fail(`скриншот ${name}: ${e}`));

/* ============ 1. ПРОРАБ: помощник + дельта-кэш + автосохранение ============ */
await page.goto(`${BASE}/login`, { waitUntil: 'domcontentloaded' });
await sleep(300);
await setToken(uiToken, uiUser);
await page.goto(`${BASE}/daily-report`, { waitUntil: 'domcontentloaded' });
await page.waitForSelector('h1', { timeout: 20000 });
await sleep(1500);

let txt = await bodyText();
if (/Помощник прораба/.test(txt)) ok('карточка «Помощник прораба» видна');
else fail('нет карточки «Помощник прораба»');
if (/Следующий шаг отчёта/.test(txt)) ok('помощник показывает следующий шаг');
else fail('нет блока следующего шага помощника');

const refCache = await page.evaluate(() => localStorage.getItem('veles_refs_cache_v1'));
if (refCache && refCache.length > 100) {
  try {
    const j = JSON.parse(refCache);
    const keys = Object.keys(j || {});
    const valid = keys.filter((k) => j[k] && Array.isArray(j[k].items) && j[k].server_time && j[k].cached_at);
    if (keys.length >= 8 && valid.length === keys.length) ok(`дельта-кэш справочников заполнен (${keys.length} ресурсов, у всех items+server_time+cached_at)`);
    else fail(`дельта-кэш неполный: ${keys.length} ключей, валидных ${valid.length}`);
  } catch { fail('дельта-кэш не парсится'); }
} else fail('veles_refs_cache_v1 пуст');

/* автосохранение погоды: вкладка «Смена и погода» → ввод → тишина 2 с → PATCH */
const clickTab = (re) => page.evaluate((s) => {
  const rx = new RegExp(s);
  const b = [...document.querySelectorAll('.tabs button')].find((x) => rx.test((x.innerText || '').trim()));
  if (b) { b.click(); return true; }
  return false;
}, re);
if (!(await clickTab('Смена и погода'))) fail('нет вкладки «Смена и погода»');
else {
  await sleep(500);
  await page.click('input[list="weather-list"]');
  await page.type('input[list="weather-list"]', 'пасмурно', { delay: 30 });
  const saved = await page.waitForFunction(
    () => /Сохранено в/.test(document.body.innerText), { timeout: 12000 },
  ).then(() => true).catch(() => false);
  if (saved) ok('автосохранение погоды сработало («Сохранено в …», без тоста)');
  else fail('автосохранение погоды не сработало за 12 с');
  const dd = await api('/api/daily-report', { token: uiToken });
  if (dd.status === 200 && dd.json && dd.json.weather === 'пасмурно') ok('погода сохранена на сервере (PATCH /api/reports/{id})');
  else fail(`погода на сервере: ${dd.status} ${dd.json && dd.json.weather}`);
}
await shot('stage-d-daily-report.png');

/* --- черновик причины отклонения в форме работ (этап 2) --- */
{
  if (!(await clickTab('Работы за смену'))) fail('нет вкладки «Работы за смену»');
  await sleep(500);
  const opened = await page.evaluate(() => {
    const b = [...document.querySelectorAll('button')].find((x) => /Добавить работу/.test(x.innerText || ''));
    if (b) { b.click(); return true; }
    return false;
  });
  if (!opened) fail('нет кнопки «Добавить работу»');
  else {
    await sleep(700);
    const clicked = await page.evaluate(() => {
      const b = [...document.querySelectorAll('button')].find((x) => /✨ Черновик/.test(x.innerText || ''));
      if (b) { b.click(); return true; }
      return false;
    });
    if (!clicked) fail('нет кнопки «✨ Черновик» в форме работ');
    else {
      const filled = await page.waitForFunction(
        () => [...document.querySelectorAll('textarea')].some((t) => /Объём принят/.test(t.value)),
        { timeout: 15000 },
      ).then(() => true).catch(() => false);
      if (filled) ok('черновик причины отклонения подставлен в форму работ');
      else fail('черновик отклонения не подставился');
    }
    await page.evaluate(() => {
      const b = [...document.querySelectorAll('button')].find((x) => (x.innerText || '').trim() === 'Отмена');
      if (b) b.click();
    });
    await sleep(400);
  }
}

/* --- виртуальный помощник (этап 1): брифинг «Сменщик» + обратная связь --- */
{
  const w0 = await api('/api/refs/workers?limit=1&active=true', { token: uiToken });
  const wid0 = (((w0.json || {}).items) || [])[0]?.id;
  const rc0 = await api('/api/reports/rollcall', {
    token: uiToken, method: 'POST',
    body: { day: new Date().toISOString().slice(0, 10), shift: 'day', brigade: [{ worker_id: wid0, present: true, hours: 0 }] },
  });
  if (rc0.status === 201) ok('перекличка с нулевыми часами создана (API) — кейс для помощника');
  else fail(`перекличка для кейса помощника: ${rc0.status}`);
  const br0 = await api('/api/assistant/briefing', { token: uiToken });
  const keys0 = ((br0.json || {}).items || []).map((x) => x.key);
  if (br0.status === 200 && br0.json.scenario === 'foreman') ok('брифинг сценария «foreman» (API)');
  else fail(`брифинг API: ${br0.status} ${br0.json && br0.json.scenario}`);
  if (keys0.includes('check.timesheet')) ok('сверка «табель без часов» в брифинге');
  else fail(`check.timesheet нет в брифинге: ${keys0.join(',')}`);

  await page.goto(`${BASE}/daily-report`, { waitUntil: 'domcontentloaded' });
  await page.waitForSelector('h1', { timeout: 20000 });
  await sleep(1500);
  txt = await bodyText();
  if (/Помощник · Сменщик/.test(txt)) ok('карточка «Помощник · Сменщик» видна');
  else fail('нет карточки виртуального помощника');
  if (/Табель: часы не проставлены/.test(txt)) ok('пункт сверки «Табель: часы не проставлены» показан');
  else fail('пункт сверки табеля не показан');

  const fbResp = page.waitForResponse(
    (r) => r.url().includes('/api/assistant/feedback') && r.request().method() === 'POST',
    { timeout: 10000 },
  ).then((r) => r.status()).catch(() => 0);
  const clicked = await page.evaluate(() => {
    const b = document.querySelector('button[title="Подсказка полезна"]');
    if (b) { b.click(); return true; }
    return false;
  });
  if (!clicked) fail('нет кнопки «Подсказка полезна»');
  else {
    const st = await fbResp;
    if (st === 200) ok('отзыв «полезно» принят (POST /api/assistant/feedback → 200)');
    else fail(`feedback статус: ${st}`);
  }
  await shot('stage-d-assistant.png');

  /* устраним замечание: проставим часы — пункт должен исчезнуть */
  const dd2 = await api('/api/daily-report', { token: uiToken });
  const rcRec = ((dd2.json || {}).rollcall || [])[0];
  if (rcRec) {
    await api(`/api/reports/${dd2.json.id}/rollcall/${rcRec.id}`, { token: uiToken, method: 'PATCH', body: { hours: 8 } });
    const br1 = await api('/api/assistant/briefing', { token: uiToken });
    const keys1 = ((br1.json || {}).items || []).map((x) => x.key);
    if (!keys1.includes('check.timesheet')) ok('после проставления часов сверка табеля исчезла');
    else fail('check.timesheet остался после часов');
  } else fail('нет записи переклички для PATCH');
}

/* --- достроим отчёт до отправленного через API (для ленты статусов) --- */
const rep = await api('/api/daily-report', { token: uiToken });
const rid = rep.json && rep.json.id;
const rdate = (rep.json && rep.json.report_date) || new Date().toISOString().slice(0, 10);
if (!rid) { fail('нет id отчёта за сегодня'); }
else {
  const w = await api('/api/refs/workers?limit=1&active=true', { token: uiToken });
  const wid = (((w.json || {}).items) || [])[0]?.id;
  await api('/api/reports/rollcall', { token: uiToken, method: 'POST', body: { day: rdate, shift: 'day', brigade: [{ worker_id: wid, present: true, hours: 8 }] } });
  const wt = await api('/api/refs/work-types?limit=1', { token: uiToken });
  const wtid = (((wt.json || {}).items) || [])[0]?.id;
  await api(`/api/reports/${rid}/work-items`, {
    token: uiToken, method: 'POST',
    body: { work_type_id: wtid, volume: 5, planned_volume: 5, hours: 4, section_id: 1, status: 'done', description: 'Смоук D' },
  });
  const sg = await api(`/api/reports/${rid}/sign`, { token: uiToken, method: 'POST', body: {} });
  const sb = await api(`/api/reports/${rid}/submit`, { token: uiToken, method: 'POST' });
  if (sg.status === 200 && sb.status === 200) ok(`отчёт ${rid} подписан и отправлен (API)`);
  else fail(`sign/submit: ${sg.status}/${sb.status}`);
}

/* ============ 2. АДМИН: дашборд + лента статусов ============ */
const adLogin = await api('/api/auth/login', { method: 'POST', body: { username: 'admin', password: 'demo123' } });
await page.evaluate(() => localStorage.clear());
await setToken(adLogin.json.access_token, adLogin.json.user);

await page.goto(`${BASE}/dashboard`, { waitUntil: 'domcontentloaded' });
await page.waitForSelector('h1', { timeout: 20000 });
await sleep(1800);
const chart = await page.evaluate(() => {
  const svg = document.querySelector('svg[viewBox="0 0 100 42"]');
  return svg ? { rects: svg.querySelectorAll('rect').length } : null;
});
if (chart && chart.rects > 0) ok(`график динамики отчётности на дашборде (${chart.rects} сегментов)`);
else fail('нет SVG-графика динамики отчётности');
txt = await bodyText();
if (/Динамика отчётности|отчётности по дням/i.test(txt)) ok('заголовок блока динамики виден');
else log('  · заголовок блока динамики не найден (не критично)');
await shot('stage-d-dashboard.png');

if (rid) {
  await page.goto(`${BASE}/reports/${rid}`, { waitUntil: 'domcontentloaded' });
  await page.waitForSelector('h1', { timeout: 20000 });
  await sleep(1500);
  txt = await bodyText();
  if (/Лента статусов и подписи/.test(txt)) ok('карточка «Лента статусов и подписи» видна');
  else fail('нет карточки ленты статусов');
  if (/Хеш-цепочка цела/.test(txt)) ok('бейдж «Хеш-цепочка цела» отображается');
  else fail('нет бейджа хеш-цепочки');
  const tlRows = await page.evaluate(() => {
    const cards = [...document.querySelectorAll('.card, section, div')];
    const c = cards.find((x) => /Лента статусов и подписи/.test(x.textContent || '') && (x.textContent || '').length < 4000);
    return c ? (c.textContent.match(/хэш:/g) || []).length : -1;
  });
  if (/Отчёт отправлен|отправлен в офис/i.test(txt)) ok('в ленте есть событие отправки');
  else fail('в ленте нет события отправки');
  if (tlRows > 0) ok(`записи подписи с хэшами в ленте: ${tlRows}`);
  else log(`  · записей с хэшами: ${tlRows} (проверка мягкая)`);
  await shot('stage-d-report-timeline.png');
}

/* ============ 3. ИНЖЕНЕР: вопросы к данным (LLM-слой, stub) ============ */
const engLogin = await api('/api/auth/login', { method: 'POST', body: { username: 'engineer', password: 'demo123' } });
await page.evaluate(() => localStorage.clear());
await setToken(engLogin.json.access_token, engLogin.json.user);
await page.goto(`${BASE}/reports`, { waitUntil: 'domcontentloaded' });
await page.waitForSelector('h1', { timeout: 20000 });
await sleep(1500);
txt = await bodyText();
if (/Помощник · Эксперт очереди/.test(txt)) ok('карточка «Помощник · Эксперт очереди» видна');
else fail('нет карточки помощника инженера');
if (/Вопросы к данным/.test(txt)) ok('панель «Вопросы к данным» видна (LLM-слой)');
else fail('нет панели «Вопросы к данным»');
const typed = await page.evaluate(() => {
  const t = document.querySelector('textarea[placeholder^="Например: сколько"]');
  if (!t) return false;
  const setter = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value').set;
  setter.call(t, 'Сколько отчётов в очереди проверки?');
  t.dispatchEvent(new Event('input', { bubbles: true }));
  return true;
});
if (!typed) fail('нет поля вопроса к данным');
else {
  const clickedAsk = await page.evaluate(() => {
    const b = [...document.querySelectorAll('button')].find((x) => /Спросить/.test(x.innerText || ''));
    if (b) { b.click(); return true; }
    return false;
  });
  if (!clickedAsk) fail('нет кнопки «Спросить»');
  else {
    const got = await page.waitForFunction(
      () => /По данным на сегодня|недоступны/.test(document.body.innerText),
      { timeout: 20000 },
    ).then(() => true).catch(() => false);
    txt = await bodyText();
    if (got && /По данным на сегодня/.test(txt)) ok('ответ по вопросу к данным показан в карточке (stub)');
    else fail('ответ на вопрос к данным не появился');
  }
}
await shot('stage-d-assistant-ask.png');

/* --- черновик причины возврата в модалке офиса (этап 2) --- */
if (rid) {
  await page.goto(`${BASE}/reports/${rid}`, { waitUntil: 'domcontentloaded' });
  await page.waitForSelector('h1', { timeout: 20000 });
  await sleep(1200);
  const openRet = await page.evaluate(() => {
    const b = [...document.querySelectorAll('button')].find((x) => /Вернуть на доработку/.test(x.innerText || ''));
    if (b) { b.click(); return true; }
    return false;
  });
  if (!openRet) fail('нет кнопки «Вернуть на доработку» у инженера');
  else {
    await sleep(500);
    const clicked = await page.evaluate(() => {
      const b = [...document.querySelectorAll('button')].find((x) => /✨ Черновик/.test(x.innerText || ''));
      if (b) { b.click(); return true; }
      return false;
    });
    if (!clicked) fail('нет кнопки «✨ Черновик» в модалке возврата');
    else {
      const filled = await page.waitForFunction(
        () => [...document.querySelectorAll('textarea')].some((t) => /возвращён на доработку/.test(t.value)),
        { timeout: 15000 },
      ).then(() => true).catch(() => false);
      if (filled) ok('черновик причины возврата подставлен в модалку офиса');
      else fail('черновик возврата не подставился');
    }
    await page.evaluate(() => {
      const b = [...document.querySelectorAll('button')].find((x) => (x.innerText || '').trim() === 'Отмена');
      if (b) b.click();
    });
    await sleep(400);
  }
}

/* ============ 8. AI-АССИСТЕНТ: проактивные напоминания (этап 3) ============ */
{
  const run = await api('/api/assistant/reminders/run', { token: at, method: 'POST' });
  if (run.status === 200) ok('админ-прогон напоминаний → 200');
  else fail(`админ-прогон напоминаний → ${run.status}`);

  const myRem = await api('/api/assistant/reminders?limit=50', { token: uiToken });
  if (myRem.status === 200 && Array.isArray(myRem.json?.items)) ok('журнал напоминаний прораба → 200');
  else fail(`журнал напоминаний → ${myRem.status}`);

  const prefs = await api('/api/assistant/prefs', { token: uiToken });
  if (prefs.status === 200 && typeof prefs.json?.assistant_reminders === 'boolean') ok('настройка напоминаний видна (opt-out)');
  else fail(`prefs → ${prefs.status}`);

  const pOff = await api('/api/assistant/prefs', { token: uiToken, method: 'POST', body: { assistant_reminders: false } });
  const pOn = await api('/api/assistant/prefs', { token: uiToken, method: 'POST', body: { assistant_reminders: true } });
  if (pOff.status === 200 && pOn.status === 200) ok('opt-out выключается и включается → 200/200');
  else fail(`opt-out → ${pOff.status}/${pOn.status}`);

  const stats = await api('/api/assistant/reminders/stats?days=7', { token: at });
  if (stats.status === 200 && typeof stats.json?.sent_total === 'number' && stats.json?.drafts_open_now != null) {
    ok(`метрика напоминаний: отправлено ${stats.json.sent_total} · черновиков ${stats.json.drafts_open_now}`);
  } else fail(`stats → ${stats.status}`);

  const statsFm = await api('/api/assistant/reminders/stats?days=7', { token: uiToken });
  if (statsFm.status === 403) ok('метрики напоминаний скрыты от прораба → 403');
  else fail(`метрики прорабу → ${statsFm.status}`);
}

/* --- уборка --- */
const off = await api(`/api/users/${uiUser.id}/deactivate`, { token: at, method: 'POST' });
log(`  временный прораб отключён: ${off.status}`);

if (errors.length) { exitCode = 1; log(`  ✗ ошибки страницы: ${errors.slice(0, 6).join(' | ')}`); }
await browser.close();
log(`\nсмоук этапа D завершён · проверок: ${checks} · проблем: ${exitCode ? 'ЕСТЬ' : 0}`);
process.exit(exitCode);
