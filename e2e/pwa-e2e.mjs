/* PWA / офлайн E2E: постоянный профиль браузера, три прогона.
 *   MODE=warm    — сервер работает: вход через форму, прогрев кэшей SW (в т.ч. справочники).
 *   MODE=offline — сервер ОСТАНОВЛЕН: приложение открывается из кэша, баннер «Нет связи»,
 *                  факт создается без связи и попадает в очередь IndexedDB.
 *   MODE=online  — сервер снова работает: очередь уходит автоматически, факт виден в API.
 * Запуск: node .smoke/pwa-e2e.mjs
 */
import puppeteer from 'puppeteer';
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';

const ROOT = path.resolve(import.meta.dirname, '..');
const BASE = process.env.BASE || 'http://127.0.0.1:8000';
const MODE = process.env.MODE || 'warm';
const PROFILE = path.join(os.tmpdir(), 'veles-e2e-profile');
const MARKER_FILE = path.join(ROOT, 'e2e/marker.txt');
const SHOTS = path.join(ROOT, 'docs/screenshots');
fs.mkdirSync(SHOTS, { recursive: true });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const log = (...a) => console.log(...a);

async function api(p, { token, method = 'GET', body } = {}) {
  try {
    const res = await fetch(BASE + p, {
      method,
      headers: { ...(token ? { Authorization: `Bearer ${token}` } : {}), ...(body ? { 'Content-Type': 'application/json' } : {}) },
      body: body ? JSON.stringify(body) : undefined,
    });
    const ct = res.headers.get('content-type') || '';
    return { status: res.status, json: ct.includes('json') ? await res.json() : null };
  } catch (e) { return { status: 0, error: String(e).slice(0, 80) }; }
}

let browser = null;
let page = null;
for (let attempt = 1; attempt <= 4 && !page; attempt++) {
  try {
    browser = await puppeteer.launch({
      headless: 'shell', timeout: 120000, protocolTimeout: 120000, userDataDir: PROFILE,
      args: ['--no-sandbox', '--no-zygote', '--single-process', '--disable-dev-shm-usage',
        '--disable-gpu', '--lang=ru-RU', '--js-flags=--jitless'],
    });
    page = await browser.newPage();
  } catch (e) {
    log(`запуск браузера (${attempt}): ${String(e).slice(0, 80)}`);
    try { await browser?.close(); } catch { /* noop */ }
    browser = null; page = null;
    await sleep(3000);
  }
}
if (!page) { log('БРАУЗЕР НЕДОСТУПЕН'); process.exit(2); }
page.setDefaultTimeout(60000);
page.setDefaultNavigationTimeout(60000);
page.on('dialog', (d) => d.accept().catch(() => {}));
const pageErrors = [];
page.on('pageerror', (e) => pageErrors.push(String(e).slice(0, 160)));

const shot = (name) => page.screenshot({ path: path.join(SHOTS, name) }).catch(() => {});

/* найти управляющий элемент в модалке по подписи поля */
async function fieldHandle(labelRe) {
  return page.evaluateHandle((re) => {
    const rx = new RegExp(re);
    const fields = [...document.querySelectorAll('.modal .field')];
    const f = fields.find((x) => rx.test((x.querySelector('span') || {}).textContent || ''));
    return f ? f.querySelector('select, input, textarea') : null;
  }, labelRe);
}

const state = async () => page.evaluate(async () => ({
  path: location.pathname,
  chars: document.body.innerText.length,
  h1: (document.querySelector('h1') || {}).textContent || '',
  banner: !!document.querySelector('.notice.warn'),
  bannerText: ((document.querySelector('.notice.warn') || {}).innerText || '').replace(/\s+/g, ' ').slice(0, 110),
  onLine: navigator.onLine,
  ctrl: !!(navigator.serviceWorker && navigator.serviceWorker.controller),
  caches: await caches.keys(),
  toast: ((document.querySelector('.toast') || {}).innerText || '').replace(/\s+/g, ' ').slice(0, 120),
  queueBadge: ((document.querySelector('header .badge') || {}).innerText || '').trim(),
}));

let exitCode = 0;
const fail = (m) => { exitCode = 1; log(`  ✗ ${m}`); };
const ok = (m) => log(`  ✓ ${m}`);

if (MODE === 'warm') {
  const health = await api('/api/health');
  if (health.status !== 200) { log('сервер не отвечает — MODE=warm невозможен'); process.exit(2); }
  await page.goto(`${BASE}/login`, { waitUntil: 'domcontentloaded' });
  await page.waitForSelector('input[type=password]', { timeout: 20000 });
  await page.evaluate(() => localStorage.clear());
  await page.type('.login-form input:not([type=password])', 'prorab');
  await page.type('input[type=password]', 'demo123');
  await shot('pwa-01-login.png');
  await Promise.all([
    page.waitForFunction(() => location.pathname !== '/login', { timeout: 30000 }),
    page.click('.login-form .btn.primary'),
  ]);
  await sleep(1500);
  let s = await state();
  if (s.path !== '/daily-report') fail(`после входа ожидался /daily-report, получен ${s.path}`);
  else ok(`вход через форму → ${s.path} «${s.h1}»`);

  /* прогрев: открываем форму факта, чтобы справочники попали в кэш SW */
  await page.goto(`${BASE}/today`, { waitUntil: 'domcontentloaded' });
  await page.waitForSelector('tbody tr, .empty', { timeout: 20000 }).catch(() => {});
  await page.evaluate(() => {
    const b = [...document.querySelectorAll('button')].find((x) => /Внести факт/.test(x.innerText));
    if (b) b.click();
  });
  await page.waitForFunction(() => {
    const sel = document.querySelector('.modal .field select');
    return sel && sel.options.length > 3;
  }, { timeout: 30000 }).catch(() => {});
  const refs = await page.evaluate(() => {
    const sel = document.querySelector('.modal .field select');
    return sel ? sel.options.length : 0;
  });
  if (refs < 4) fail(`справочник видов работ не загрузился (опций: ${refs})`);
  else ok(`форма факта открыта, видов работ в списке: ${refs}`);
  await shot('pwa-02-fact-form.png');
  await page.evaluate(() => {
    const b = [...document.querySelectorAll('.modal footer .btn')].find((x) => /Отмена/.test(x.innerText));
    if (b) b.click();
  });
  for (const r of ['/facts', '/reports', '/daily-report', '/profile']) {
    await page.goto(BASE + r, { waitUntil: 'domcontentloaded' });
    await sleep(900);
  }
  s = await state();
  ok(`кэши SW: ${s.caches.join(', ')} · controller: ${s.ctrl}`);
  const apiCache = await page.evaluate(async () => {
    const c = await caches.open((await caches.keys()).find((k) => k.includes('api')));
    return (await c.keys()).length;
  });
  log(`  в кэше API записей: ${apiCache}`);
  if (apiCache < 5) fail('кэш API почти пуст — офлайн-режим не сможет показать данные');
}

if (MODE === 'offline') {
  const health = await api('/api/health');
  if (health.status === 200) { log('сервер ОТВЕЧАЕТ — для MODE=offline его нужно остановить'); process.exit(2); }
  await page.goto(`${BASE}/daily-report`, { waitUntil: 'domcontentloaded' });
  await sleep(2500);
  let s = await state();
  log(`  экран из кэша: «${s.h1}» ${s.chars} симв., баннер: ${s.banner}`);
  if (!s.banner) fail('в офлайне нет баннера «Нет связи»');
  else ok(`баннер: ${s.bannerText}`);
  if (s.chars < 400) fail('офлайн-экран пустой — app-shell/данные не отдались из кэша');
  else ok(`данные показалиcь из кэша (${s.chars} симв.)`);
  await shot('pwa-03-offline-daily-report.png');

  /* ввод факта без связи → очередь IndexedDB */
  const marker = `ОФЛАЙН-ТЕСТ-${Date.now().toString(36).toUpperCase()}`;
  fs.writeFileSync(MARKER_FILE, marker);
  await page.goto(`${BASE}/today`, { waitUntil: 'domcontentloaded' });
  await sleep(1500);
  await page.evaluate(() => {
    const b = [...document.querySelectorAll('button')].find((x) => /Внести факт/.test(x.innerText));
    if (b) b.click();
  });
  const hasForm = await page.waitForFunction(() => {
    const sel = document.querySelector('.modal .field select');
    return sel && sel.options.length > 3;
  }, { timeout: 25000 }).then(() => true).catch(() => false);
  if (!hasForm) {
    fail('офлайн форма факта не открылась (справочники не отдались из кэша)');
  } else {
    const wt = await fieldHandle('^Вид работ');
    const options = await page.evaluate((h) => [...h.options].map((o) => ({ v: o.value, t: o.text })), wt);
    const pick = options.find((o) => o.v && !/Изготовление арматурных деталей/i.test(o.t));
    await wt.select(pick.v);
    const vol = await fieldHandle('^Объём');
    await vol.click({ clickCount: 3 });
    await vol.type('7.5');
    const desc = await fieldHandle('^Описание');
    if (desc) await desc.type(marker);
    await sleep(300);
    const offlineNotice = await page.evaluate(() => /офлайн-очередь/i.test(document.querySelector('.modal').innerText));
    if (!offlineNotice) fail('форма не предупредила, что факт уйдёт в офлайн-очередь');
    await shot('pwa-04-offline-fact-form.png');
    await page.evaluate(() => {
      const b = [...document.querySelectorAll('.modal footer .btn')].find((x) => /Записать факт/.test(x.innerText));
      if (b) b.click();
    });
    await sleep(1500);
    s = await state();
    log(`  тост: ${s.toast || '—'} · очередь: ${s.queueBadge || '—'}`);
    if (!/устройств|очеред/i.test(s.toast)) fail('нет подтверждения, что факт сохранён на устройстве');
    else ok(`факт «${pick.t}» 7.5 принят без связи: ${s.toast}`);

    /* панель очереди */
    await page.evaluate(() => {
      const b = [...document.querySelectorAll('header button')].find((x) => /⇅/.test(x.innerText));
      if (b) b.click();
    });
    await sleep(700);
    const q = await page.evaluate(() => ({
      items: [...document.querySelectorAll('.queue-item')].map((n) => n.innerText.replace(/\s+/g, ' ').slice(0, 110)),
    }));
    log(`  в очереди: ${q.items.length} → ${q.items[0] || '—'}`);
    if (!q.items.length) fail('очередь IndexedDB пуста после офлайн-ввода');
    else ok('запись в очереди IndexedDB есть');
    await shot('pwa-05-offline-queue.png');
  }
}

if (MODE === 'online') {
  const marker = fs.existsSync(MARKER_FILE) ? fs.readFileSync(MARKER_FILE, 'utf8').trim() : '';
  const health = await api('/api/health');
  if (health.status !== 200) { log('сервер не отвечает — MODE=online невозможен'); process.exit(2); }
  await page.goto(`${BASE}/daily-report`, { waitUntil: 'domcontentloaded' });
  /* автоотправка очереди: 2.5 с таймер + запрос */
  await page.waitForFunction(() => {
    const b = document.querySelector('.notice.warn');
    return !b || !/Нет связи/.test(b.innerText);
  }, { timeout: 20000 }).catch(() => {});
  await sleep(2500);
  let s = await state();
  if (s.banner) fail(`баннер «Нет связи» остался после восстановления связи: ${s.bannerText}`);
  else ok('связь восстановлена — баннер убран');

  const q = await page.evaluate(async () => {
    const dbs = await indexedDB.databases();
    return dbs.map((d) => d.name);
  });
  log(`  IndexedDB: ${q.join(', ') || '—'}`);

  /* проверка на сервере: факт из очереди дошёл */
  const login = await api('/api/auth/login', { method: 'POST', body: { username: 'prorab', password: 'demo123' } });
  const token = login.json && login.json.access_token;
  const today = new Date().toISOString().slice(0, 10);
  let found = null;
  if (marker && token) {
    const r = await api(`/api/facts?date_from=${today}&date_to=${today}&limit=200`, { token });
    const items = (r.json && r.json.items) || [];
    for (const it of items) {
      const full = await api(`/api/facts/${it.id}`, { token });
      if (full.json && JSON.stringify(full.json).includes(marker)) { found = full.json; break; }
    }
  }
  if (!found) fail(`факт с маркером ${marker || '(нет)'} не найден на сервере — очередь не отправилась`);
  else ok(`факт из офлайн-очереди на сервере: #${found.id} «${found.work_type}» ${found.volume} ${found.unit || ''} (${found.fact_date})`);

  /* очередь в UI пуста */
  await page.evaluate(() => {
    const b = [...document.querySelectorAll('header button')].find((x) => /⇅/.test(x.innerText));
    if (b) b.click();
  });
  await sleep(800);
  const panel = await page.evaluate(() => ({
    empty: /Очередь пуста/.test(document.body.innerText),
    items: document.querySelectorAll('.queue-item').length,
  }));
  if (panel.items) fail(`в очереди осталось записей: ${panel.items}`);
  else ok('очередь очищена (данные на сервере)');
  await page.evaluate(() => {
    const b = [...document.querySelectorAll('.modal footer .btn')].find((x) => /Закрыть|Отмена/.test(x.innerText));
    if (b) b.click();
  });
  await shot('pwa-06-online-synced.png');
}

if (pageErrors.length) { exitCode = 1; log(`  ✗ ошибки страницы: ${pageErrors.join(' | ')}`); }
await browser.close();
log(`\nMODE=${MODE} завершён · проблем: ${exitCode}`);
process.exit(exitCode);
