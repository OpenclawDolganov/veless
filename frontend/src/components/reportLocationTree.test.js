import { strict as assert } from 'node:assert';
import { test } from 'node:test';
import { reportLocationOptions, albumsInBranch, defaultBranch } from './reportLocationTree.js';

const node = (type, id, name, children = []) => ({ type, id, name, children });
const tree = {
  tree: [node('zone', 1, 'Объект', [
    node('zone', 2, 'Здание', [
      node('section', 1, 'Секция 1', [node('album', 1, 'А1')]),
      node('section', 2, 'Секция 2', [node('album', 2, 'А2')]),
    ]),
    node('zone', 3, 'Другая зона', [node('section', 3, 'Секция 3', [node('album', 3, 'А3')])]),
    node('zone', 4, 'Пустая зона'),
  ])],
  unattached: [node('section', 4, 'Секция без зоны', [node('album', 4, 'А4')]),
    node('album', 5, 'А5')],
};
const { branches, albums } = reportLocationOptions(tree, (n) => n.name, 'Без привязки');

test('branch labels show at most two tree levels and albums show only their own name', () => {
  assert.equal(branches.find((x) => x.key === 'zone:1').title, 'Объект');
  assert.equal(branches.find((x) => x.key === 'zone:2').title, 'Объект → Здание');
  assert.equal(branches.find((x) => x.key === 'section:1').title, 'Здание → Секция 1');
  assert.equal(branches.find((x) => x.key === 'section:4').title, 'Секция без зоны');
  assert.equal(albums.find((x) => x.key === 'album:1').title, 'А1');
  assert.equal(albums.find((x) => x.key === 'album:5').title, 'А5');
  assert.equal(branches.some((x) => x.key === 'unlinked'), true);
  assert.deepEqual(albums.find((x) => x.key === 'album:1').ids, { zone_id: 2, section_id: 1, album_id: 1 });
});

test('albums belong only to the selected branch including its nested sections', () => {
  const ids = (key) => albumsInBranch(albums, key).map((x) => x.ids.album_id);
  assert.deepEqual(ids('zone:1'), [1, 2, 3]);
  assert.deepEqual(ids('zone:2'), [1, 2]);
  assert.deepEqual(ids('section:1'), [1]);
  assert.deepEqual(ids('zone:4'), []);
  assert.deepEqual(ids('section:4'), [4]);
  assert.deepEqual(ids('unlinked'), [5]);
  assert.deepEqual(ids(''), []);
});

test('saved album, section, zone and missing legacy locations choose a safe branch', () => {
  assert.equal(defaultBranch({ album_id: 2, section_id: 2, zone_id: 2 }, branches, albums), 'section:2');
  assert.equal(defaultBranch({ album_id: 5 }, branches, albums), 'unlinked');
  assert.equal(defaultBranch({ section_id: 4 }, branches, albums), 'section:4');
  assert.equal(defaultBranch({ zone_id: 2 }, branches, albums), 'zone:2');
  assert.equal(defaultBranch({ album_id: 999 }, branches, albums), '');
  assert.equal(defaultBranch({ album_id: 2, section_id: 1 }, branches, albums), '');
  assert.equal(defaultBranch({ section_id: 2, zone_id: 3 }, branches, albums), '');
  assert.equal(defaultBranch({}, branches, albums), '');
});

test('tree entries whose recorded parent is inaccessible are not selectable', () => {
  const broken = { unattached: [
    { ...node('section', 9, 'Без действующей зоны', [node('album', 11, 'А11')]), zone_id: 99 },
    { ...node('album', 10, 'Без действующей секции'), section_id: 99 },
  ] };
  const result = reportLocationOptions(broken, (n) => n.name, 'Без привязки');
  assert.equal(result.branches.find((b) => b.key === 'section:9').missingParent, true);
  assert.equal(result.albums.find((a) => a.key === 'album:10').missingParent, true);
  assert.equal(result.albums.find((a) => a.key === 'album:11').missingParent, true);
});
