// Group by identity, since different foremen can have the same name.
export function groupByForeman(reports) {
  const groups = new Map();
  for (const report of reports) {
    if (!groups.has(report.foreman_id)) {
      groups.set(report.foreman_id, {
        foreman_id: report.foreman_id, foreman: report.foreman, code: report.code,
        night: null, day: null,
      });
    }
    groups.get(report.foreman_id)[report.shift] = report;
  }
  return [...groups.values()].map((group) => {
    const submitted = [group.night, group.day].filter((report) => report?.people != null);
    return { ...group, total: submitted.length ? submitted.reduce((sum, report) => sum + report.people, 0) : null };
  }).sort((a, b) => a.foreman.localeCompare(b.foreman, 'ru')
    || a.code.localeCompare(b.code, 'ru') || a.foreman_id - b.foreman_id);
}
