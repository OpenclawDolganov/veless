/* Смоук-тест фронтенда в реальном браузере (Chromium headless).
 * Проходит все страницы под каждой демо-ролью, собирает: ошибки консоли, падения
 * React, неуспешные ответы API, проверку ролевых guard'ов и офлайн-режим.
 * Запуск: node .smoke/smoke.mjs   (бэкенд на :8000 с DEMO_DATA=1, фронтенд собран)
 */
import puppeteer from 'puppeteer';
import fs from 'node:fs';
import path from 'node:path';

const ROOT = path.resolve(import.meta.dirname, '..');
const BASE = process.env.BASE || 'http://127.0.0.1:8000';
const SHOTS = process.env.SHOTS === '0' ? null : path.join(ROOT, 'docs/screenshots');
if (SHOTS) fs.mkdirSync(SHOTS, { recursive: true });

const USERS = [
  { login: 'prorab', password: 'demo123', routes: 'foreman' },
  { login: 'prorab2', password: 'demo123', routes: 'foreman' },
  { login: 'shop_foreman', password: 'demo123', routes: 'foreman' },
  { login: 'manager', password: 'demo123', routes: 'office' },
  { login: 'engineer', password: 'demo123', routes: 'editor' },
  { login: 'admin', password: 'demo123', routes: 'admin' },
];

const COMMON = ['/daily-report', '/reports', '/today', '/facts', '/profile'];
const OFFICE = ['/dashboard', '/progress', '/headcount', '/timesheet', '/structure', '/work-places',
  '/concrete', '/rebar', '/reports-center', '/phase2'];
const EDITOR = ['/refs', '/import'];
const ADMIN = ['/users', '/audit'];
const FORBIDDEN = {
  foreman: [...OFFICE, ...EDITOR, ...ADMIN],
  office: [...EDITOR, ...ADMIN],
  editor: [...ADMIN],
  admin: [],
};
const ROUTES = {
  foreman: [...COMMON, '/shop/my-day'],
  office: [...COMMON, ...OFFICE],
  editor: [...COMMON, ...OFFICE, ...EDITOR],
  admin: [...COMMON, ...OFFICE, ...EDITOR, ...ADMIN],
};

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function api(pathname, { token, method = 'GET', body } = {}) {
  const res = await fetch(BASE + pathname, {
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

/* Chrome в тесной песочнице иногда не отвечает на newPage() — повторяем запуск. */
let browser = null;
for (let attempt = 1; attempt <= 4 && !browser; attempt++) {
  try {
    const b = await puppeteer.launch({
      headless: 'shell',       // chrome-headless-shell: лёгкий и стабильный в песочнице
      timeout: 120000,
      protocolTimeout: 120000,
      args: ['--no-sandbox', '--no-zygote', '--single-process', '--disable-dev-shm-usage',
        '--disable-gpu', '--hide-scrollbars', '--disable-extensions', '--mute-audio', '--lang=ru-RU',
        '--js-flags=--jitless'],
    });
    await b.newPage().then((p) => p.close());   // прогрев: проверяем, что CDP отвечает
    browser = b;
  } catch (e) {
    console.log(`запуск браузера, попытка ${attempt}: ${String(e).slice(0, 90)}`);
    try { await browser?.close(); } catch { /* noop */ }
    browser = null;
    await sleep(3000);
  }
}
if (!browser) { console.log('БРАУЗЕР НЕДОСТУПЕН'); process.exit(2); }
console.log('браузер запущен');

const results = [];
let fails = 0;
const fail = (msg) => { fails++; console.log(`  ✗ ${msg}`); };

async function newPage() {
  for (let i = 0; i < 3; i++) {
    try {
      const p = await browser.newPage();
      p.setDefaultTimeout(60000);
      p.setDefaultNavigationTimeout(60000);
      return p;
    } catch (e) { await sleep(2000); }
  }
  throw new Error('newPage failed');
}
const shared = await newPage();

/* Ждём, пока экран отрисуется (заголовок/таблица/уведомление), а не фиксированную паузу. */
async function settle(page, ms = 400) {
  await page.waitForSelector('h1, .notice, .empty, tbody tr, .kpi', { timeout: 20000 }).catch(() => {});
  await sleep(ms);
}

for (const u of USERS) {
  try {
  const auth = await api('/api/auth/login', { method: 'POST', body: { username: u.login, password: u.password } });
  if (auth.status !== 200) { fail(`login ${u.login} → ${auth.status}`); continue; }
  const token = auth.json.access_token;
  const me = auth.json.user;
  console.log(`\n=== ${u.login} · роль ${me.role} · landing ${auth.json.landing} · язык ${me.language || 'ru'} ===`);

  /* id для детальных страниц */
  const extra = [];
  const reps = await api(`/api/reports?limit=5&foreman_id=${me.id}`, { token });
  const repItems = (reps.json && reps.json.items) || [];
  if (repItems.length) extra.push(`/reports/${repItems[0].id}`);
  const facts = await api(`/api/facts?limit=5&foreman_id=${me.id}`, { token });
  const factItems = (facts.json && facts.json.items) || [];
  if (factItems.length) extra.push(`/facts/${factItems[0].id}`);

  const page = shared;
  await page.setViewport({ width: 1440, height: 1000 });
  const errors = [];
  const apiCalls = [];
  page.on('console', (m) => {
    if (m.type() === 'error' || m.type() === 'warning') {
      const t = m.text();
      if (/Failed to load resource: the server responded with a status of (401|403)/.test(t)) return;
      if (/service worker|React DevTools|favicon/i.test(t)) return;
      errors.push(`${m.type()}: ${t.slice(0, 200)}`);
    }
  });
  page.on('pageerror', (e) => errors.push(`pageerror: ${String(e).slice(0, 240)}`));
  page.on('response', (r) => {
    const url = r.url();
    if (!url.includes('/api/')) return;
    apiCalls.push({ url: url.replace(BASE, ''), status: r.status() });
    if (r.status() >= 400 && r.status() !== 403 && r.status() !== 401) {
      errors.push(`API ${r.status()} ${url.replace(BASE, '')}`);
    }
  });
  page.on('requestfailed', (r) => {
    const f = r.failure();
    if (f && !/ERR_ABORTED|ERR_INTERNET_DISCONNECTED|ERR_NAME_NOT_RESOLVED/.test(f.errorText)) {
      errors.push(`requestfailed ${r.url().replace(BASE, '')}: ${f.errorText}`);
    }
  });

  /* вход: сначала форма логина (проверяем страницу), затем токен в localStorage */
  await page.goto(`${BASE}/login`, { waitUntil: 'domcontentloaded', timeout: 45000 });
  await sleep(400);
  const loginOk = await page.evaluate(() => !!document.querySelector('input[type=password]'));
  if (!loginOk) fail('страница /login не показала форму входа');
  await page.evaluate((t, usr) => {
    localStorage.setItem('veles_token', t);
    localStorage.setItem('veles_user', JSON.stringify(usr));
  }, token, me);

  for (const route of [...ROUTES[u.routes], ...extra, '/no-such-page']) {
    const is404 = route.startsWith('/no-such');
    const before = errors.length;
    const beforeCalls = apiCalls.length;
    await page.goto(BASE + route, { waitUntil: 'domcontentloaded', timeout: 45000 })
      .catch((e) => errors.push(`goto ${route}: ${e.message.slice(0, 120)}`));
    await settle(page, 500);
    const info = await page.evaluate(() => {
      const h1 = document.querySelector('h1, .page-title');
      const notes = [...document.querySelectorAll('.notice')].map((n) => n.innerText.trim().replace(/\s+/g, ' ').slice(0, 120));
      const empties = [...document.querySelectorAll('.empty')].map((n) => n.innerText.trim().slice(0, 80));
      return {
        path: location.pathname,
        title: h1 ? h1.textContent.trim().slice(0, 70) : '',
        chars: (document.body.innerText || '').length,
        notices: notes,
        empties,
        rows: document.querySelectorAll('tbody tr').length,
      };
    });
    const newErrors = errors.slice(before);
    const calls = apiCalls.slice(beforeCalls).map((c) => `${c.status} ${c.url}`);
    const treeCalls = calls.filter((c) => c.endsWith(' /api/object-tree')).length;
    const treeProblem = ['/structure', '/work-places'].includes(route)
      && (info.title !== 'Древо объекта' || treeCalls !== 1);
    const bad = !is404 && (newErrors.length > 0 || info.chars < 120 || treeProblem);
    if (bad) fail(`${route}: ${newErrors.join(' | ') || (treeProblem
      ? `древо не загрузилось или повторяет запросы (заголовок: «${info.title}», запросов: ${treeCalls})`
      : `мало контента (${info.chars} симв.)`)}`);
    results.push({ user: u.login, role: me.role, route, ...info, errors: newErrors, calls, bad });
    const marks = [];
    if (info.rows) marks.push(`${info.rows} строк`);
    if (info.notices.length) marks.push(`уведомл. ${info.notices.length}`);
    if (info.empties.length) marks.push(`пусто: ${info.empties[0]}`);
    console.log(`  ${bad ? '✗' : '✓'} ${route.padEnd(20)} «${info.title}» ${String(info.chars).padStart(5)} симв. ${marks.join(' · ')}`);
    if (info.notices.length && !bad) info.notices.slice(0, 2).forEach((n) => console.log(`      ℹ ${n}`));

    if (SHOTS && !is404 && (u.login === 'admin' || (u.login === 'prorab' && ['/daily-report', '/reports', '/today', '/facts', '/shop/my-day'].includes(route)))) {
      const name = (u.login === 'admin' ? '' : 'foreman-') + (route.replace(/^\//, '').replace(/\//g, '-') || 'home');
      await page.screenshot({ path: path.join(SHOTS, `${name}.png`) }).catch(() => {});
    }
  }

  /* guard'ы: чужие разделы показывают 403, а не данные */
  for (const route of FORBIDDEN[u.routes]) {
    await page.goto(BASE + route, { waitUntil: 'domcontentloaded', timeout: 45000 });
    await settle(page, 250);
    const guard = await page.evaluate(() => ({
      path: location.pathname,
      forbidden: /403|Доступ запрещён|недостаточно прав/i.test(document.body.innerText || ''),
      rows: document.querySelectorAll('tbody tr').length,
    }));
    const ok = guard.path !== route || (guard.forbidden && guard.rows === 0);
    if (!ok) fail(`GUARD ${route}: показал данные (${guard.rows} строк) вместо 403`);
    else console.log(`  ✓ GUARD ${route.padEnd(16)} → ${guard.path === route ? '403 без данных' : `редирект ${guard.path}`}`);
  }

  await page.evaluate(() => localStorage.clear()).catch(() => {});
  } catch (e) { fail(`${u.login}: ${String(e).slice(0, 200)}`); }
}

/* Сбой дерева должен быть виден пользователю и устраняться повторным запросом. */
console.log('\n=== древо объекта: ошибка и повторная загрузка ===');
{
  const page = shared;
  let treeRequests = 0;
  const intercept = (request) => {
    if (new URL(request.url()).pathname === '/api/object-tree' && ++treeRequests === 1) {
      return request.respond({ status: 503, contentType: 'application/json', body: '{"detail":"Тестовая ошибка"}' });
    }
    return request.continue();
  };
  try {
    const auth = await api('/api/auth/login', { method: 'POST', body: { username: 'engineer', password: 'demo123' } });
    if (auth.status !== 200) throw new Error(`login: ${auth.status}`);
    await page.setBypassServiceWorker(true);
    await page.goto(`${BASE}/login`, { waitUntil: 'domcontentloaded' });
    await page.evaluate((t, usr) => {
      localStorage.setItem('veles_token', t); localStorage.setItem('veles_user', JSON.stringify(usr));
    }, auth.json.access_token, auth.json.user);
    await page.setRequestInterception(true);
    page.on('request', intercept);
    await page.goto(`${BASE}/structure`, { waitUntil: 'domcontentloaded' });
    await page.waitForFunction(() => document.querySelector('.notice.err')?.innerText.includes('Тестовая ошибка'), { timeout: 20000 });
    await page.evaluate(() => [...document.querySelectorAll('button')].find((b) => b.textContent.trim() === 'Повторить').click());
    await page.waitForFunction(() => document.querySelector('h1')?.textContent.trim() === 'Древо объекта', { timeout: 20000 });
    await sleep(500);
    if (treeRequests !== 2) throw new Error(`запросов дерева: ${treeRequests}, ожидалось 2`);
    console.log('  ✓ Ошибка показана, повторная загрузка успешна');
  } catch (e) {
    fail(`древо объекта: ${String(e).slice(0, 200)}`);
  } finally {
    page.off('request', intercept);
    await page.setRequestInterception(false);
    await page.setBypassServiceWorker(false);
  }
}

/* --- офлайн-режим: PWA, очередь фактов в IndexedDB --- */
console.log('\n=== офлайн-режим (PWA) ===');
{
  const auth = await api('/api/auth/login', { method: 'POST', body: { username: 'prorab', password: 'demo123' } });
  const page = shared;
  await page.setViewport({ width: 1440, height: 1000 });
  const offlineErrors = [];
  page.on('pageerror', (e) => offlineErrors.push(String(e).slice(0, 200)));
  await page.goto(`${BASE}/daily-report`, { waitUntil: 'domcontentloaded' });
  await page.evaluate((t, usr) => {
    localStorage.setItem('veles_token', t); localStorage.setItem('veles_user', JSON.stringify(usr));
  }, auth.json.access_token, auth.json.user);
  await page.goto(`${BASE}/daily-report`, { waitUntil: 'domcontentloaded' });
  await sleep(1500);
  const caps = await page.evaluate(async () => {
    const regs = 'serviceWorker' in navigator ? await navigator.serviceWorker.getRegistrations() : [];
    return { sw: 'serviceWorker' in navigator, registered: regs.length, idb: 'indexedDB' in window };
  });
  console.log(`  serviceWorker: ${caps.sw ? 'есть' : 'нет'}, зарегистрирован: ${caps.registered}, indexedDB: ${caps.idb ? 'есть' : 'нет'}`);

  await page.setOfflineMode(true);
  await page.reload({ waitUntil: 'domcontentloaded' });
  await page.waitForSelector('.notice.warn', { timeout: 20000 }).catch(() => {});
  await sleep(600);
  const offline = await page.evaluate(() => ({
    text: (document.body.innerText || '').replace(/\s+/g, ' ').slice(0, 400),
    banner: /офлайн|нет связи|offline/i.test(document.body.innerText || ''),
    onLine: navigator.onLine,
    chars: (document.body.innerText || '').length,
  }));
  console.log(`  app-shell из кэша отрисулся: ${offline.chars} симв.`);
  if (offline.chars < 400) fail('после перезагрузки в офлайне app-shell не отрисуовался из кэша');
  console.log(`  перезагрузка офлайн: баннер «нет связи» — ${offline.banner ? 'да' : 'нет'} (onLine=${offline.onLine})`);
  /* Эмуляция CDP Network.setEmulateNetworkConditions в этой песочнице не рвёт связь
   * (запросы доходят до сервера), поэтому настоящий офлайн проверяется отдельно:
   * .smoke/pwa-e2e.mjs при остановленном бэкенде. Здесь — только app-shell и кэши. */
  if (!caps.registered) fail('service worker не зарегистрировался');
  if (SHOTS) await page.screenshot({ path: path.join(SHOTS, 'offline-daily-report.png') }).catch(() => {});
  await page.setOfflineMode(false);
}

await browser.close();
fs.writeFileSync(path.join(ROOT, 'e2e/smoke-report.json'), JSON.stringify(results, null, 2));
const pages = results.length;
console.log(`\nИТОГО: проверено ${pages} экранов под ${USERS.length} ролями · проблем: ${fails}`);
process.exit(fails ? 1 : 0);
