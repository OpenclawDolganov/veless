/* Скриншоты ключевых экранов (desktop 1440×1000 и mobile 390×844) для документации.
 * Результат: docs/screenshots/*.png + галерея docs/shots/index.html.
 * Запуск: node e2e/shots.mjs   (бэкенд с DEMO_DATA=1 на :8000)
 */
import puppeteer from 'puppeteer';
import fs from 'node:fs';
import path from 'node:path';

const ROOT = path.resolve(import.meta.dirname, '..');
const BASE = process.env.BASE || 'http://127.0.0.1:8000';
const SHOTS = path.join(ROOT, 'docs/screenshots');
const GALLERY = path.join(ROOT, 'docs/shots');
fs.mkdirSync(SHOTS, { recursive: true });
fs.mkdirSync(GALLERY, { recursive: true });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function api(p, { token, method = 'GET', body } = {}) {
  const res = await fetch(BASE + p, {
    method,
    headers: { ...(token ? { Authorization: `Bearer ${token}` } : {}), ...(body ? { 'Content-Type': 'application/json' } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  });
  const ct = res.headers.get('content-type') || '';
  return { status: res.status, json: ct.includes('json') ? await res.json() : null };
}

const PLAN = [
  { user: 'prorab', pages: ['/daily-report', '/today', '/facts', '/reports', '/shop/my-day', '/profile'], tag: 'Прораб · РУ' },
  { user: 'prorab2', pages: ['/daily-report', '/facts'], tag: 'Прораб · ҚАЗ (i18n)' },
  { user: 'admin', pages: ['/dashboard', '/reports', '/progress', '/headcount', '/timesheet', '/structure', '/work-places',
    '/concrete', '/rebar', '/reports-center', '/refs', '/import', '/users', '/audit'], tag: 'Администратор' },
  { user: 'manager', pages: ['/dashboard', '/headcount'], tag: 'Руководитель проекта' },
];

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
    console.log(`запуск (${a}): ${String(e).slice(0, 80)}`);
    try { await browser?.close(); } catch { /* noop */ }
    browser = null; page = null;
    await sleep(3000);
  }
}
if (!page) { console.log('БРАУЗЕР НЕДОСТУПЕН'); process.exit(2); }
page.setDefaultTimeout(60000);
page.setDefaultNavigationTimeout(60000);
page.on('dialog', (d) => d.accept().catch(() => {}));

const gallery = [];

async function shoot(route, name, caption, mobile) {
  await page.setViewport(mobile ? { width: 390, height: 844 } : { width: 1440, height: 1000 });
  await page.goto(BASE + route, { waitUntil: 'domcontentloaded' });
  await page.waitForSelector('h1, .notice, .empty, tbody tr, .kpi', { timeout: 20000 }).catch(() => {});
  await sleep(900);
  const file = `${name}${mobile ? '-mobile' : ''}.png`;
  await page.screenshot({ path: path.join(SHOTS, file) });
  gallery.push({ file: `../screenshots/${file}`, caption: `${caption}${mobile ? ' · мобильный' : ''}` });
  console.log(`  ✓ ${file}`);
}

/* экран входа */
await page.setViewport({ width: 1440, height: 1000 });
await page.goto(`${BASE}/login`, { waitUntil: 'domcontentloaded' });
await page.waitForSelector('input[type=password]', { timeout: 20000 });
await sleep(600);
await page.screenshot({ path: path.join(SHOTS, 'login-desktop.png') });
gallery.push({ file: '../screenshots/login-desktop.png', caption: 'Вход в систему (демо-логины)' });
await page.setViewport({ width: 390, height: 844 });
await sleep(400);
await page.screenshot({ path: path.join(SHOTS, 'login-mobile.png') });
gallery.push({ file: '../screenshots/login-mobile.png', caption: 'Вход в систему · мобильный' });
console.log('  ✓ login-desktop.png / login-mobile.png');

for (const grp of PLAN) {
  const auth = await api('/api/auth/login', { method: 'POST', body: { username: grp.user, password: 'demo123' } });
  if (auth.status !== 200) { console.log(`  ✗ вход ${grp.user}: ${auth.status}`); continue; }
  const token = auth.json.access_token;
  const me = auth.json.user;
  await page.goto(`${BASE}/login`, { waitUntil: 'domcontentloaded' });
  await sleep(300);
  await page.evaluate((t, u) => {
    localStorage.setItem('veles_token', t);
    localStorage.setItem('veles_user', JSON.stringify(u));
  }, token, me);

  let repId = null;
  for (const route of grp.pages) {
    let r = route;
    if (route === '/reports' && !repId) {
      const list = await api(`/api/reports?limit=3&foreman_id=${me.id}`, { token });
      const items = (list.json && list.json.items) || [];
      if (items.length) repId = items[0].id;
    }
    const slug = r.replace(/^\//, '').replace(/\//g, '-') || 'home';
    await shoot(r, `${grp.user}-${slug}`, `${grp.tag}: ${r}`, false);
    if (['/daily-report', '/facts', '/dashboard', '/reports'].includes(r)) {
      await shoot(r, `${grp.user}-${slug}`, `${grp.tag}: ${r}`, true);
    }
    if (r === '/reports' && repId) {
      await shoot(`/reports/${repId}`, `${grp.user}-report-detail`, `${grp.tag}: отчёт · карточка`, false);
    }
  }
}

/* галерея */
const html = `<!doctype html>
<html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ВелесстройМонтаж — превью экранов</title>
<style>
 body{font:14px/1.5 system-ui,-apple-system,'Segoe UI',Roboto,sans-serif;margin:0;background:#0f172a;color:#e2e8f0}
 header{padding:22px 26px;background:#111c33;border-bottom:1px solid #24324f}
 h1{margin:0 0 6px;font-size:20px} .muted{color:#93a4c3}
 .grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(360px,1fr));gap:18px;padding:22px 26px}
 figure{margin:0;background:#16233d;border:1px solid #24324f;border-radius:10px;overflow:hidden}
 figure img{display:block;width:100%;background:#fff}
 figcaption{padding:8px 12px;font-size:12.5px;color:#c6d3ea}
 a{color:#7fb2ff}
</style></head><body>
<header><h1>ВелесстройМонтаж · учёт строительных работ — превью экранов</h1>
<div class="muted">Аэровокзальный комплекс «Аэропорт Горно-Алтайск» · демо-данные (DEMO_DATA=1) ·
полные файлы — в <a href="../screenshots/">docs/screenshots/</a></div></header>
<div class="grid">
${gallery.map((g) => `<figure><img src="${g.file}" alt="${g.caption}" loading="lazy"><figcaption>${g.caption}</figcaption></figure>`).join('\n')}
</div>
</body></html>
`;
fs.writeFileSync(path.join(GALLERY, 'index.html'), html);
console.log(`\nгалерея: docs/shots/index.html (${gallery.length} кадров)`);
await browser.close();
