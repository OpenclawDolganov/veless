const OBJECT_NAMES = {
  'взис': 'vzis',
  'аэровокзальный комплекс': 'terminal',
};

// A more specific named branch takes precedence over its parent object.
function objectForPath(path) {
  const parts = (path || '').split('→');
  for (let i = parts.length - 1; i >= 0; i -= 1) {
    const object = OBJECT_NAMES[parts[i].trim().toLocaleLowerCase('ru')];
    if (object) return object;
  }
  return null;
}

export function objectPeople(reports, shift, object) {
  const submitted = reports.filter((report) => report.shift === shift && report.people != null);
  if (!submitted.length) return '—';
  return submitted.reduce((total, report) => total + (report.places || []).reduce(
    (sum, place) => sum + (objectForPath(place.path) === object ? place.count : 0), 0), 0);
}

export function albumPeople(reports) {
  const submitted = reports.filter((report) => report.people != null);
  // Older cached responses may not contain album totals.
  if (submitted.some((report) => !Array.isArray(report.albums))) return null;
  const totals = new Map();
  for (const report of submitted) {
    for (const album of report.albums) {
      const existing = totals.get(album.album_id);
      if (existing) existing.count += album.count;
      else totals.set(album.album_id, { ...album });
    }
  }
  return [...totals.values()].sort((a, b) => {
    if (a.album_id == null) return 1;
    if (b.album_id == null) return -1;
    return (a.code || '').localeCompare(b.code || '', 'ru', { numeric: true }) || a.album_id - b.album_id;
  });
}
