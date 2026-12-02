import assert from 'node:assert/strict';
import { test } from 'node:test';
import { canOpenBuiltin } from '../src/pageAccess.js';

test('page rules restrict existing routes and cannot grant access above legacy limits', () => {
  assert.equal(canOpenBuiltin('manager', { '/daily-report': 'link' }, '/daily-report'), true);
  assert.equal(canOpenBuiltin('manager', { '/reports': 'closed' }, '/Reports/123/'), false);
  assert.equal(canOpenBuiltin('engineer', { '/facts': 'closed' }, '/facts/321'), false);
  assert.equal(canOpenBuiltin('foreman', { '/headcount': 'menu' }, '/headcount'), false);
  assert.equal(canOpenBuiltin('observer', { '/structure': 'menu' }, '/structure'), false);
  assert.equal(canOpenBuiltin('observer', {}, '/profile'), true);
});
