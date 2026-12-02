import { canOpenPage } from './pageAccess.js';

export const ICON = {
  daily: '📝', today: '🗓', facts: '🧾', shop: '🏭', headcount: '👷', reports: '📚',
  dash: '📊', progress: '📈', structure: '🗂', places: '📍', concrete: '🧱', rebar: '🔩',
  center: '🖨', refs: '📖', import: '⬆️', users: '👤', audit: '🛡', phase: '🚧', profile: '⚙️',
  bell: '🔔', timesheet: '🕒',
};

function navFor(role, code) {
  const work = [];
  const office = [];
  const modules = [];
  const admin = [];
  modules.push({ to: '/structure', t: 'nav.structure', ico: ICON.structure });
  if (role === 'foreman') {
    work.push({ to: '/daily-report', t: 'nav.daily', ico: ICON.daily });
    // Вкладка «Работы сегодня» (/today) скрыта из меню прораба по требованию.
    work.push({ to: '/facts', t: 'nav.facts', ico: ICON.facts });
    if (String(code || '').startsWith('ЦЕХ')) work.push({ to: '/shop/my-day', t: 'nav.shopday', ico: ICON.shop });
    work.push({ to: '/reports', t: 'nav.reports', ico: ICON.reports });
  } else {
    office.push({ to: '/dashboard', t: 'nav.dashboard', ico: ICON.dash });
    office.push({ to: '/reports', t: 'nav.reports', ico: ICON.reports });
    office.push({ to: '/progress', t: 'nav.progress', ico: ICON.progress });
    office.push({ to: '/headcount', t: 'nav.headcount', ico: ICON.headcount });
    office.push({ to: '/daily-headcount', t: 'nav.dailyHeadcount', ico: ICON.headcount });
    office.push({ to: '/timesheet', t: 'nav.timesheet', ico: ICON.timesheet });
    office.push({ to: '/facts', t: 'nav.facts', ico: ICON.facts });
    modules.push({ to: '/concrete', t: 'nav.concrete', ico: ICON.concrete });
    modules.push({ to: '/rebar', t: 'nav.rebar', ico: ICON.rebar });
    modules.push({ to: '/reports-center', t: 'nav.reportscenter', ico: ICON.center });
    admin.push({ to: '/refs', t: 'nav.refs', ico: ICON.refs });
    admin.push({ to: '/import', t: 'nav.import', ico: ICON.import });
    if (role === 'admin') {
      admin.push({ to: '/users', t: 'nav.users', ico: ICON.users });
      admin.push({ to: '/audit', t: 'nav.audit', ico: ICON.audit });
      admin.push({ to: '/admin/access', label: 'Роли и доступ', ico: ICON.audit });
      admin.push({ to: '/admin/pages', label: 'Конструктор страниц', ico: ICON.refs });
    }
    admin.push({ to: '/phase2', t: 'nav.phase2', ico: ICON.phase });
  }
  return [
    { title: 'nav.work', items: work },
    { title: 'nav.office', items: office },
    { title: 'nav.modules', items: modules },
    { title: 'nav.admin', items: admin },
  ].filter((g) => g.items.length);
}


// Use the same presentation for each built-in page in every role.
const catalogGroups = [...navFor('foreman', 'ЦЕХ'), ...navFor('admin')];
const catalog = new Map(catalogGroups.flatMap(({ items }) => items)
  .filter(({ to }) => !to.startsWith('/admin/')).map((item) => [item.to, item]));

export function navigationGroups({ role, baseRole, code, builtin, foreman, rules, labels }) {
  const templateRole = builtin ? role : (baseRole || (foreman ? 'foreman' : 'engineer'));
  // Custom role page grants, rather than the user's code, decide whether the shop is shown.
  const groups = navFor(templateRole, builtin ? code : 'ЦЕХ').map((group) => ({
    ...group, items: group.items.filter(({ to }) =>
      ((builtin ? role : baseRole) === 'admin' && to.startsWith('/admin/')) || canOpenPage(role, rules, to)),
  })).filter(({ items }) => items.length);
  const seen = new Set(groups.flatMap(({ items }) => items.map(({ to }) => to)));

  if (!builtin) {
    // Place additional opened pages in the same groups used by built-in roles.
    for (const group of catalogGroups) {
      for (const item of group.items) {
        if (item.to.startsWith('/admin/') || seen.has(item.to) ||
            !Object.hasOwn(labels || {}, item.to) || !canOpenPage(role, rules, item.to)) continue;
        let target = groups.find((g) => g.title === group.title);
        if (!target) {
          target = { title: group.title, items: [] };
          groups.push(target);
        }
        target.items.push(item);
        seen.add(item.to);
      }
    }
  }

  const added = Object.entries(labels || {}).filter(([to]) =>
    !seen.has(to) && canOpenPage(role, rules, to)).map(([to, label]) =>
    catalog.get(to) || { to, label, ico: ICON.refs });
  if (added.length) groups.push({ title: builtin ? 'Дополнительные разделы' : 'nav.work', items: added });
  return groups;
}
