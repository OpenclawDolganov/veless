import { test, beforeEach, afterEach } from 'node:test';
import assert from 'node:assert/strict';

const storage = new Map([['veles_token', 'test-token']]);
globalThis.localStorage = { getItem: (key) => storage.get(key) || null };
globalThis.window = { location: { origin: 'http://localhost' }, addEventListener() {} };
const { openPrint } = await import('../src/api.js');
let tab;
let originalFetch;

beforeEach(() => {
  const button = {
    onclick: 'window.print()',
    removeAttribute(name) { if (name === 'onclick') this.onclick = null; },
    addEventListener(name, fn) { if (name === 'click') this.click = fn; },
  };
  tab = {
    opener: {}, closed: false, button, prints: 0,
    close() { this.closed = true; }, print() { this.prints += 1; },
    document: {
      open() {}, write(html) { this.html = html; }, close() {},
      querySelector(selector) { return selector === '.toolbar button' ? button : null; },
    },
  };
  window.open = () => tab;
  originalFetch = globalThis.fetch;
});

afterEach(() => { globalThis.fetch = originalFetch; });

test('print fetches with authorization and opens the returned form', async () => {
  let requested;
  globalThis.fetch = async (url, opts) => {
    requested = { url, opts };
    return new Response('<html><body>Отчёт</body></html>', { status: 200 });
  };
  await openPrint('/api/reports/7/print');
  assert.equal(requested.url, 'http://localhost/api/reports/7/print');
  assert.equal(requested.opts.headers.Authorization, 'Bearer test-token');
  assert.match(tab.document.html, /Отчёт/);
  assert.equal(tab.opener, null);
  assert.equal(tab.button.onclick, null);
  tab.button.click();
  assert.equal(tab.prints, 1);
});

test('blocked popup reports an error without making a request', async () => {
  window.open = () => null;
  globalThis.fetch = () => { throw new Error('unexpected request'); };
  await assert.rejects(openPrint('/api/reports/7/print'), /всплывающие окна/);
});

test('failed request closes the blank tab and reports an error', async () => {
  globalThis.fetch = async () => new Response('', { status: 403 });
  await assert.rejects(openPrint('/api/reports/7/print'), /Не удалось выгрузить файл/);
  assert.equal(tab.closed, true);
});
