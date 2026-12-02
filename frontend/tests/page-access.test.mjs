import assert from 'node:assert/strict';
import { test } from 'node:test';
import { canOpenBuiltin, canOpenPage } from '../src/pageAccess.js';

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
