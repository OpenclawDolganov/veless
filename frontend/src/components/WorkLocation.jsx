import React from 'react';
import { get } from '../api';
import { useLoad } from '../store';
import { Select } from './ui';

export const placeValue = ({ album_id, section_id, zone_id } = {}) => (
  album_id ? `album:${album_id}` : section_id ? `section:${section_id}` : zone_id ? `zone:${zone_id}` : ''
);

function branchOptions(nodes, path = [], location = {}, out = []) {
  for (const node of nodes) {
    const name = node.type === 'album' ? node.code : node.name;
    const ids = { ...location, [`${node.type}_id`]: node.id };
    const next = [...path, name];
    out.push({ key: `${node.type}:${node.id}`, type: node.type, ids, title: next.join(' → ') });
    branchOptions(node.children || [], next, ids, out);
  }
  return out;
}

export function useWorkLocations(siteId, skip = false) {
  return useLoad(() => get('/api/object-tree', { site_id: siteId, with_stats: false }), [siteId, skip], { skip });
}

export function WorkLocation({ value = '', onChange, placeholder = 'Все ветки', disabled, siteId,
  currentIds, currentPath, sharedTree, filter = false, albumsOnly = false, ...props }) {
  const ownTree = useWorkLocations(siteId, !!sharedTree);
  const tree = sharedTree || ownTree;
  const data = tree.data || {};
  const options = [
    ...branchOptions(data.tree || []),
    ...branchOptions(data.unattached || [], ['Без привязки']),
  ];
  const current = options.find((node) => node.key === value);
  const mismatch = currentIds && current && ['section_id', 'zone_id'].some(
    (id) => currentIds[id] != null && currentIds[id] !== current.ids[id],
  );
  const shownValue = mismatch ? 'previous' : value;

  return (
    <Select aria-label="Место выполнения работ" title={currentPath} value={shownValue}
      disabled={disabled || tree.loading || !!tree.error}
      placeholder={tree.error ? 'Древо не загрузилось' : tree.loading ? 'Загрузка древа…' : placeholder}
      onChange={(e) => {
        const node = options.find((n) => n.key === e.target.value);
        const ids = node?.ids || {};
        const selection = filter && node ? { [`${node.type}_id`]: ids[`${node.type}_id`] } : ids;
        onChange({ section_id: null, album_id: null, zone_id: null, ...selection }, node?.key || '');
      }} {...props}>
      {value && (mismatch || !current) && (
        <option value={shownValue} disabled>{currentPath || 'Текущее место вне доступных веток'}</option>
      )}
      {options.filter((node) => !albumsOnly || node.type === 'album').map((node) => <option key={node.key} value={node.key}>{node.title}</option>)}
    </Select>
  );
}
