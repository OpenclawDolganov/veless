import { strict as assert } from 'node:assert';
import { test } from 'node:test';
import { hasWorkAssignment } from './rdWorkAssignments.js';

test('recognizes saved assignments and compatible legacy defaults without marking other tables', () => {
  const options = { work_bindings: { 3: [20], 4: [404] }, rebar_work_id: '10' };
  assert.equal(hasWorkAssignment({ id: 1, kind: 'spec_rebar', quantity: '10', work_ids: [10] }, options), true);
  assert.equal(hasWorkAssignment({ id: 5, kind: 'spec_rebar', quantity: '0', work_ids: [10] }, options), false);
  assert.equal(hasWorkAssignment({ id: 2, kind: 'spec_coupler', work_ids: [10, 20] }, options), false);
  assert.equal(hasWorkAssignment({ id: 3, kind: 'spec_coupler', work_ids: [20] }, options), true);
  assert.equal(hasWorkAssignment({ id: 4, kind: 'spec_assembly', work_ids: [20] }, options), false);
});
