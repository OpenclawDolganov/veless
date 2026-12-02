import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import vm from 'node:vm';

test('configurable pages and role settings never enter the offline cache', () => {
  let fetchHandler;
  const context = {
    self: {
      location: { origin: 'https://example.test' },
      addEventListener(name, handler) { if (name === 'fetch') fetchHandler = handler; },
    },
    URL,
  };
  vm.runInNewContext(readFileSync(new URL('../public/sw.js', import.meta.url), 'utf8'), context);
  for (const prefix of ['/api', '/api/v1']) {
    for (const path of ['/pages/summary', '/access/context', '/admin/access/roles', '/admin/pages/summary/history']) {
      fetchHandler({
        request: { method: 'GET', url: `https://example.test${prefix}${path}` },
        respondWith() { assert.fail(`Offline cache intercepted ${prefix}${path}`); },
      });
    }
  }
});
