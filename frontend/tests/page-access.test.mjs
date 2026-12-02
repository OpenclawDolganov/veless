import assert from 'node:assert/strict';
import { test } from 'node:test';
import { canOpenBuiltin, canOpenPage, rolePageAccess } from '../src/pageAccess.js';

test('page rules restrict existing routes and cannot grant access above legacy limits', () => {
  assert.equal(canOpenBuiltin('manager', { '/daily-report': 'link' }, '/daily-report'), true);
  assert.equal(canOpenBuiltin('manager', { '/reports': 'closed' }, '/Reports/123/'), false);
  assert.equal(canOpenBuiltin('engineer', { '/facts': 'closed' }, '/facts/321'), false);
  assert.equal(canOpenBuiltin('foreman', { '/headcount': 'menu' }, '/headcount'), false);
  assert.equal(canOpenBuiltin('observer', { '/structure': 'menu' }, '/structure'), false);
  assert.equal(canOpenBuiltin('observer', {}, '/profile'), true);
});


test('page grants do not grant the original module or its detail routes', () => {
  assert.equal(canOpenPage('observer', {}, '/headcount'), false);
  assert.equal(canOpenPage('observer', { '/headcount': 'menu' }, '/Headcount/'), true);
  assert.equal(canOpenBuiltin('observer', { '/headcount': 'menu' }, '/headcount'), false);
  assert.equal(canOpenPage('observer', { '/reports': 'link' }, '/reports/123'), false);
  assert.equal(canOpenPage('engineer', { '/reports': 'closed' }, '/reports/123'), false);
});


test('role editor shows the effective access for defaults and existing rules', () => {
  const foreman = { code: 'foreman', builtin: true, page_modes: {} };
  const manager = { code: 'manager', builtin: true, page_modes: {} };
  const custom = { code: 'observer', builtin: false, page_modes: {} };
  assert.equal(rolePageAccess(foreman, '/daily-report'), 'open');
  assert.equal(rolePageAccess(foreman, '/dashboard'), 'closed');
  assert.equal(rolePageAccess(manager, '/dashboard'), 'open');
  assert.equal(rolePageAccess(manager, 'custom:test'), 'closed');
  assert.equal(rolePageAccess(custom, '/daily-report'), 'closed');
  for (const mode of ['menu', 'link']) {
    assert.equal(rolePageAccess({ ...custom, page_modes: { '/dashboard': mode } }, '/dashboard'), 'open');
  }
  assert.equal(rolePageAccess({ ...manager, page_modes: { '/dashboard': 'closed' } }, '/dashboard'), 'closed');
});
