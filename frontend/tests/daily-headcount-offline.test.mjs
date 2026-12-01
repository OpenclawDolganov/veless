import { strict as assert } from 'node:assert';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import vm from 'node:vm';

test('offline daily headcount only uses a cache entry for the requested date', async () => {
  const handlers = {};
  const entries = new Map([
    ['https://example.test/api/headcount/daily-dashboard?on_date=2025-01-01', '{"date":"2025-01-01"}'],
    ['https://example.test/api/headcount/daily-dashboard?on_date=2025-01-02', '{"date":"2025-01-02"}'],
    ['https://example.test/api/v1/headcount/daily-dashboard?on_date=2025-01-01', '{"date":"2025-01-01"}'],
  ]);
  const context = {
    self: { location: { origin: 'https://example.test' }, addEventListener: (name, fn) => { handlers[name] = fn; } },
    URL, Response, Headers,
    fetch: async () => { throw new Error('offline'); },
    caches: { open: async () => ({ match: async (request, options) => {
      const key = options.ignoreSearch
        ? [...entries.keys()].find((item) => item.split('?')[0] === request.url.split('?')[0])
        : request.url;
      return entries.has(key) ? new Response(entries.get(key)) : undefined;
    } }) },
  };
  vm.runInNewContext(readFileSync(new URL('../public/sw.js', import.meta.url), 'utf8'), context);
  async function offline(url) {
    let response;
    handlers.fetch({ request: { method: 'GET', url }, respondWith: (promise) => { response = promise; } });
    return response;
  }
  const second = await offline('https://example.test/api/headcount/daily-dashboard?on_date=2025-01-02');
  assert.equal((await second.json()).date, '2025-01-02');
  assert.equal(second.headers.get('X-Veles-Offline'), '1');
  const missing = await offline('https://example.test/api/headcount/daily-dashboard?on_date=2025-01-03');
  assert.equal(missing.status, 503);
  const versioned = await offline('https://example.test/api/v1/headcount/daily-dashboard?on_date=2025-01-02');
  assert.equal(versioned.status, 503);
});
