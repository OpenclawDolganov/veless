import React, { useState } from 'react';
import { get } from '../api';
import { useLoad } from '../store';
import { useCatalogText } from '../catalogTranslations';
import { useI18n } from '../i18n';
import { Select } from './ui';
import { reportLocationOptions, albumsInBranch, defaultBranch } from './reportLocationTree';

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


/* Header selector: a branch and only the albums below it in the object tree. */
export function ReportWorkLocation({ value, tree, disabled, onChange, style }) {
  const { t } = useI18n();
  const localize = useCatalogText();
  const [preferredBranch, setPreferredBranch] = useState(null);
  const data = tree.data || {};
  const nameOf = (node) => {
    const name = localize(node.type, node.id, node.name);
    return node.type === 'album' ? (name && name !== node.name ? `${node.code} · ${name}` : node.code) : name;
  };
  const { branches, albums } = reportLocationOptions(data, nameOf, t('place.unlinked'));
  const fallback = defaultBranch(value, branches, albums);
  const preferred = branches.find((b) => b.key === preferredBranch);
  const hasValue = !!(value.album_id || value.section_id || value.zone_id);
  const matches = preferred && (!hasValue || !!fallback) && (value.album_id
    ? albumsInBranch(albums, preferred.key).some((a) => a.ids.album_id === value.album_id)
    : preferred.key === fallback || (preferred.key === 'unlinked' && !hasValue));
  const branchKey = matches ? preferred.key : fallback;
  const selectedBranch = branches.find((b) => b.key === branchKey);
  const selectedAlbums = albumsInBranch(albums, branchKey);
  const unavailable = hasValue && !fallback;
  const emptyPlace = { section_id: null, album_id: null, zone_id: null };
  const locked = disabled || tree.loading || !!tree.error;
  const unavailablePath = value.work_place_path?.split(' → ').slice(-2).join(' → ');
  return <div style={{ display: 'grid', gap: 6, ...style }} title={unavailable ? unavailablePath : selectedBranch?.title}>
    {unavailable && <span className="tiny muted">{unavailablePath || t('place.outside')}</span>}
    <Select aria-label={t('fact.place')} value={branchKey} disabled={locked}
      placeholder={tree.error ? t('place.error') : tree.loading ? t('common.loading') : t('place.none')}
      onChange={(e) => {
        const branch = branches.find((b) => b.key === e.target.value);
        setPreferredBranch(branch?.key || null);
        onChange({ ...emptyPlace, ...(branch?.ids || {}) });
      }}>
      {branches.map((branch) => <option key={branch.key} value={branch.key} disabled={branch.missingParent}>{branch.title}</option>)}
    </Select>
    <Select aria-label={t('place.album')} value={selectedAlbums.some((a) => a.ids.album_id === value.album_id)
      ? `album:${value.album_id}` : ''} disabled={locked || !selectedBranch}
      placeholder={t('place.albumNone')}
      onChange={(e) => {
        const album = selectedAlbums.find((a) => a.key === e.target.value);
        onChange({ ...emptyPlace, ...(album?.ids || selectedBranch?.ids || {}) });
      }}>
      {selectedAlbums.map((album) => <option key={album.key} value={album.key} disabled={album.missingParent}>{album.title}</option>)}
    </Select>
  </div>;
}
