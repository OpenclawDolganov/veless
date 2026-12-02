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
