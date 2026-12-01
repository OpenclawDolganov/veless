import React from 'react';
import { get } from '../api';
import { useLoad } from '../store';
import { useCatalogText } from '../catalogTranslations';
import { useI18n } from '../i18n';
import { Select } from './ui';

export const placeValue = ({ album_id, section_id, zone_id } = {}) => (
  album_id ? `album:${album_id}` : section_id ? `section:${section_id}` : zone_id ? `zone:${zone_id}` : ''
);

function branchOptions(nodes, nameOf, path = [], location = {}, out = []) {
  for (const node of nodes) {
    const name = nameOf(node);
    const ids = { ...location, [`${node.type}_id`]: node.id };
    const next = [...path, name];
    out.push({ key: `${node.type}:${node.id}`, type: node.type, ids, title: next.join(' → ') });
    branchOptions(node.children || [], nameOf, next, ids, out);
  }
  return out;
}

export function useWorkLocations(siteId, skip = false) {
  return useLoad(() => get('/api/object-tree', { site_id: siteId, with_stats: false }), [siteId, skip], { skip });
}

export function WorkLocation({ value = '', onChange, placeholder, disabled, siteId,
  currentIds, currentPath, sharedTree, filter = false, albumsOnly = false, hierarchical = false, ...props }) {
  const { t } = useI18n();
  const localize = useCatalogText();
  const nameOf = (node) => {
    const name = localize(node.type, node.id, node.name);
    return node.type === 'album' ? (name && name !== node.name ? `${node.code} · ${name}` : node.code) : name;
  };
  const prompt = placeholder ?? t('place.all');
  const ownTree = useWorkLocations(siteId, !!sharedTree);
  const tree = sharedTree || ownTree;
  const data = tree.data || {};
  const options = [
    ...branchOptions(data.tree || [], nameOf),
    ...branchOptions(data.unattached || [], nameOf, [t('place.unlinked')]),
  ];
  const current = options.find((node) => node.key === value);
  const mismatch = currentIds && current && ['section_id', 'zone_id'].some(
    (id) => currentIds[id] != null && currentIds[id] !== current.ids[id],
  );
  const shownValue = mismatch ? 'previous' : value;

  if (hierarchical) {
    const roots = [...(data.tree || []), ...(data.unattached || [])];
    const pathTo = (nodes, key, parents = []) => {
      for (const node of nodes) {
        const path = [...parents, node];
        if (`${node.type}:${node.id}` === key) return path;
        const found = pathTo(node.children || [], key, path);
        if (found) return found;
      }
      return null;
    };
    const path = mismatch ? null : pathTo(roots, value);
    const levels = [];
    let siblings = roots;
    for (let i = 0; i === 0 || siblings.length; i += 1) {
      const selected = path?.[i];
      levels.push(<Select key={i} aria-label={i === 0 ? (props['aria-label'] || t('fact.place')) : t('place.next', { level: i + 1 })}
        value={selected ? `${selected.type}:${selected.id}` : ''} disabled={disabled || tree.loading || !!tree.error || !roots.length}
        onChange={(e) => {
          const parent = i > 0 ? path?.[i - 1] : null;
          const key = e.target.value || (parent ? `${parent.type}:${parent.id}` : '');
          const node = options.find((n) => n.key === key);
          onChange({ section_id: null, album_id: null, zone_id: null, ...(node?.ids || {}) }, node?.key || '');
        }} placeholder={i === 0 ? (tree.error ? t('place.error') : tree.loading ? t('common.loading') : prompt) : t('place.pickNext')}>
        {siblings.map((node) => <option key={`${node.type}:${node.id}`} value={`${node.type}:${node.id}`}>
          {nameOf(node)}{(data.unattached || []).includes(node) ? ` (${t('place.unlinked')})` : ''}
        </option>)}
      </Select>);
      if (!selected) break;
      siblings = selected.children || [];
    }
    return <div style={{ display: 'grid', gap: 6, ...props.style }} title={currentPath}>
      {value && !path && <span className="tiny muted">{currentPath || t('place.outside')}</span>}
      {levels}
    </div>;
  }

  return (
    <Select aria-label={t('fact.place')} title={currentPath} value={shownValue}
      disabled={disabled || tree.loading || !!tree.error}
      placeholder={tree.error ? t('place.error') : tree.loading ? t('common.loading') : prompt}
      onChange={(e) => {
        const node = options.find((n) => n.key === e.target.value);
        const ids = node?.ids || {};
        const selection = filter && node ? { [`${node.type}_id`]: ids[`${node.type}_id`] } : ids;
        onChange({ section_id: null, album_id: null, zone_id: null, ...selection }, node?.key || '');
      }} {...props}>
      {value && (mismatch || !current) && (
        <option value={shownValue} disabled>{currentPath || t('place.outside')}</option>
      )}
      {options.filter((node) => !albumsOnly || node.type === 'album').map((node) => <option key={node.key} value={node.key}>{node.title}</option>)}
    </Select>
  );
}
