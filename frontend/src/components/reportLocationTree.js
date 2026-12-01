// Keep parent IDs from the same tree used by the object structure page.
export function reportLocationOptions(data, nameOf, unlinkedLabel) {
  const branches = [];
  const albums = [];
  const visit = (nodes, names = [], ids = {}, parents = [], missingAncestor = false) => {
    for (const node of nodes || []) {
      const key = `${node.type}:${node.id}`;
      const name = nameOf(node);
      const nextNames = [...names, name];
      const nextIds = { ...ids, [`${node.type}_id`]: node.id };
      const missingParent = missingAncestor || (node.type === 'section' && node.zone_id != null && node.zone_id !== ids.zone_id)
        || (node.type === 'album' && node.section_id != null && node.section_id !== ids.section_id);
      const entry = { key, type: node.type, ids: nextIds,
        title: node.type === 'album' ? name : nextNames.slice(-2).join(' → '), parents, missingParent };
      if (node.type === 'album') albums.push(entry);
      else branches.push(entry);
      visit(node.children, nextNames, nextIds, [...parents, key], missingParent);
    }
  };
  visit(data.tree);
  visit(data.unattached);
  const unlinked = albums.filter((album) => !album.parents.length);
  if (unlinked.length) branches.push({ key: 'unlinked', title: unlinkedLabel, ids: {}, type: 'unlinked' });
  return { branches, albums };
}

export function albumsInBranch(albums, branchKey) {
  return albums.filter((album) => branchKey === 'unlinked'
    ? !album.parents.length : album.parents.includes(branchKey));
}

export function defaultBranch(value, branches, albums) {
  if (value?.album_id) {
    const album = albums.find((a) => a.ids.album_id === value.album_id);
    if (!album || album.missingParent || ['section_id', 'zone_id'].some((key) => value[key] != null && value[key] !== album.ids[key])) return '';
    return album.parents.at(-1) || 'unlinked';
  }
  if (value?.section_id) return branches.some((b) => b.key === `section:${value.section_id}` && !b.missingParent
    && (value.zone_id == null || value.zone_id === b.ids.zone_id)) ? `section:${value.section_id}` : '';
  if (value?.zone_id) return branches.some((b) => b.key === `zone:${value.zone_id}`)
    ? `zone:${value.zone_id}` : '';
  return '';
}
