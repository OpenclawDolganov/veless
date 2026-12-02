import assert from 'node:assert/strict';
import { test } from 'node:test';
import { navigationGroups } from './navigation.js';

const flatten = (groups) => groups.flatMap(({ title, items }) => items.map((item) => ({ group: title, ...item })));
const make = ({ role, builtin, foreman, paths, code = '' }) => navigationGroups({
  role, code, builtin, foreman,
  rules: Object.fromEntries(paths.map((path) => [path, 'menu'])),
  labels: Object.fromEntries(paths.map((path) => [path, path])),
});

test('custom foreman sees the same icons, translated names and group as a shop foreman', () => {
  const paths = ['/daily-report', '/facts', '/shop/my-day', '/reports', '/structure'];
  const custom = flatten(make({ role: 'shop-crew', builtin: false, foreman: true, paths }));
  const original = flatten(make({ role: 'foreman', builtin: true, foreman: true, code: 'ЦЕХ-01', paths }));
  assert.deepEqual(custom, original);
  assert.deepEqual(custom.filter((item) => item.group === 'nav.work').map((item) => item.ico),
    ['📝', '🧾', '🏭', '📚']);
});

test('office and foreman extra page grants use the same symbols and localized titles', () => {
  const paths = ['/dashboard', '/daily-report', '/shop/my-day', '/facts', '/reports',
    '/progress', '/headcount', '/daily-headcount', '/timesheet', '/structure', '/concrete',
    '/rebar', '/reports-center', '/refs', '/import', '/users', '/audit', '/phase2'];
  const admin = flatten(make({ role: 'admin', builtin: true, foreman: false, paths }));
  const expected = new Map(admin.filter((item) => paths.includes(item.to)).map((item) => [item.to, item]));
  for (const foreman of [false, true]) {
    const entries = flatten(make({ role: 'custom', builtin: false, foreman, paths }));
    assert.equal(entries.length, paths.length);
    assert.equal(new Set(entries.map((item) => item.to)).size, paths.length);
    for (const item of entries) {
      assert.equal(item.ico, expected.get(item.to).ico, item.to);
      assert.equal(item.t, expected.get(item.to).t, item.to);
    }
    assert.ok(!entries.some((item) => item.to.startsWith('/admin/')));
  }
});

test('only granted pages appear for new roles and admin-only screens never leak', () => {
  const entries = flatten(navigationGroups({
    role: 'custom', builtin: false, foreman: true,
    rules: { '/daily-report': 'menu', '/facts': 'closed' },
    labels: { '/daily-report': 'Ежедневный отчёт', '/facts': 'Факты', '/dashboard': 'Дашборд' },
  }));
  assert.deepEqual(entries.map((item) => item.to), ['/daily-report']);
});

test('additional granted built-in pages retain their normal icon and translated title', () => {
  const entries = flatten(make({ role: 'engineer', builtin: true, foreman: false, paths: ['/daily-report'] }));
  const daily = entries.find((item) => item.to === '/daily-report');
  assert.equal(daily.ico, '📝');
  assert.equal(daily.t, 'nav.daily');
  assert.equal(daily.group, 'Дополнительные разделы');
});

test('opened native pages retain the symbols from the original built-in navigation', () => {
  // These symbols are the built-in menu contract from before configurable roles.
  const symbols = {
    '/daily-report': '📝', '/facts': '🧾', '/shop/my-day': '🏭', '/reports': '📚',
    '/structure': '🗂', '/dashboard': '📊', '/progress': '📈', '/headcount': '👷',
    '/daily-headcount': '👷', '/timesheet': '🕒', '/concrete': '🧱', '/rebar': '🔩',
    '/reports-center': '🖨', '/refs': '📖', '/import': '⬆️', '/users': '👤',
    '/audit': '🛡', '/phase2': '🚧',
  };
  for (const foreman of [false, true]) {
    const items = flatten(make({ role: 'custom', builtin: false, foreman, paths: Object.keys(symbols) }));
    assert.deepEqual(Object.fromEntries(items.map(({ to, ico }) => [to, ico])), symbols);
  }
});

test('administrator-based role sees administration links without bypassing closed pages', () => {
  const entries = flatten(navigationGroups({
    role: 'custom-admin', baseRole: 'admin', builtin: false, foreman: false,
    rules: { '/dashboard': 'menu', '/users': 'closed' },
    labels: { '/dashboard': 'Dashboard', '/users': 'Users' },
  }));
  assert.ok(entries.some(({ to }) => to === '/admin/access'));
  assert.ok(entries.some(({ to }) => to === '/admin/pages'));
  assert.ok(!entries.some(({ to }) => to === '/users'));
  assert.equal(entries.find(({ to }) => to === '/dashboard').ico, '📊');
});
