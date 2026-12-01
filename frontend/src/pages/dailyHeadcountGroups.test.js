import { strict as assert } from 'node:assert';
import { test } from 'node:test';
import { groupByForeman } from './dailyHeadcountGroups.js';

test('groups both shifts by foreman and sorts names, keeping namesakes separate', () => {
  const rows = groupByForeman([
    { foreman_id: 1, foreman: 'Яковлев', code: 'ПС-1', shift: 'night', people: 4, report_id: 1 },
    { foreman_id: 2, foreman: 'Алексеев', code: 'ПС-2', shift: 'day', people: null, report_id: 2 },
    { foreman_id: 1, foreman: 'Яковлев', code: 'ПС-1', shift: 'day', people: 3, report_id: 3 },
    { foreman_id: 3, foreman: 'Яковлев', code: 'ПС-3', shift: 'night', people: 0, report_id: 4 },
  ]);
  assert.deepEqual(rows.map((r) => r.foreman_id), [2, 1, 3]);
  assert.equal(rows[0].total, null);
  assert.equal(rows[0].night, null);
  assert.equal(rows[0].day.report_id, 2);
  assert.equal(rows[1].total, 7);
  assert.deepEqual([rows[1].night.report_id, rows[1].day.report_id], [1, 3]);
  assert.equal(rows[2].total, 0);
  assert.equal(rows[2].day, null);
});

test('no created reports produces an empty table', () => {
  assert.deepEqual(groupByForeman([]), []);
});
