import { strict as assert } from 'node:assert';
import { test } from 'node:test';
import { albumPeople, objectPeople } from '../src/pages/dailyHeadcountTotals.js';

test('object totals use submitted places within each shift and respect filtered reports', () => {
  const reports = [
    { shift: 'night', people: 5, places: [
      { path: 'Аэровокзальный комплекс → Основное здание → Секция 1', count: 2 },
      { path: 'Аэровокзальный комплекс → ВЗиС → Сети', count: 1 },
      { path: null, count: 2 },
    ] },
    { shift: 'night', people: null, places: [{ path: 'ВЗиС', count: 99 }] },
    { shift: 'day', people: 3, places: [
      { path: 'взис → Участок', count: 2 },
      { path: 'Аэровокзальный комплекс → Секция 2', count: 1 },
    ] },
    { shift: 'day', people: 1, places: [{ path: 'Другой объект', count: 1 }] },
  ];
  assert.equal(objectPeople(reports, 'night', 'vzis'), 1);
  assert.equal(objectPeople(reports, 'night', 'terminal'), 2);
  assert.equal(objectPeople(reports, 'day', 'vzis'), 2);
  assert.equal(objectPeople(reports, 'day', 'terminal'), 1);
  assert.equal(objectPeople(reports.slice(3), 'day', 'terminal'), 0);
  assert.equal(objectPeople(reports.slice(1, 2), 'night', 'vzis'), '—');
});

test('album totals combine terminal albums from selected submitted reports', () => {
  const reports = [
    { people: 3, albums: [{ album_id: null, code: null, count: 1 }], terminal_albums: [{ album_id: 1, code: 'КЖ-2', count: 2 }] },
    { people: 3, terminal_albums: [{ album_id: 1, code: 'КЖ-2', count: 1 }, { album_id: 2, code: 'КЖ-10', count: 2 }] },
    { people: null, terminal_albums: [{ album_id: 1, code: 'КЖ-2', count: 99 }] },
  ];
  assert.deepEqual(albumPeople(reports), [
    { album_id: 1, code: 'КЖ-2', count: 3 },
    { album_id: 2, code: 'КЖ-10', count: 2 },
  ]);
  assert.equal(albumPeople(reports.slice(0, 1))[0].count, 2);
  assert.deepEqual(albumPeople([{ people: 1, terminal_albums: [] }]), []);
  assert.equal(albumPeople([{ people: 1, albums: [{ album_id: null, count: 1 }] }]), null);
});
