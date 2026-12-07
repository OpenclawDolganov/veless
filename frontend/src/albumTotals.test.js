import { strict as assert } from 'node:assert';
import { test } from 'node:test';
import { albumTotals } from './albumTotals.js';

test('album totals combine construction rows only for the same material and unit', () => {
  const rows = [
    { id: 1, material_id: 4, name: 'Материал', unit: 'м3', plan: 3, actual: 1, construction_id: 2 },
    { id: 2, material_id: 4, name: 'Материал', unit: 'м³', plan: 5, actual: 2, construction_id: 3 },
    { id: 3, material_id: 4, name: 'Материал', unit: 'кг', plan: null, actual: 10, construction_id: 3 },
    { id: 4, material_id: 5, name: 'Материал', unit: 'м³', plan: 7, actual: 3, construction_id: 3 },
    { id: 5, material_id: 4, name: 'Материал', unit: 'м³', plan: 20, actual: 20, is_active: false },
  ];
  const result = albumTotals(rows, { ref: 'material_id', name: 'name', plan: 'plan', actual: 'actual' });
  assert.deepEqual(result.map(({ material_id, unit, plan, actual }) => [material_id, unit, plan, actual]),
    [[4, 'м³', 8, 3], [4, 'кг', null, 10], [5, 'м³', 7, 3]]);
  assert.equal(rows[0].plan, 3);
});
