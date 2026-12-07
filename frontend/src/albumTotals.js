/** Read-only totals, leaving the source rows and their edit targets intact. */
export function albumTotals(rows, { ref, name, plan, actual }) {
  const groups = new Map();
  for (const row of rows) {
    if (row.is_active === false) continue;
    const unit = row.unit?.replace('м3', 'м³');
    const key = JSON.stringify([row[ref] ?? row[name], unit]);
    if (!groups.has(key)) groups.set(key, {
      ...row, id: key, unit, [plan]: null, [actual]: 0,
    });
    const group = groups.get(key);
    if (row[plan] != null) group[plan] = (group[plan] || 0) + row[plan];
    group[actual] += row[actual] || 0;
  }
  return [...groups.values()];
}
