const OFFICE = ['engineer', 'manager', 'admin'];
const EDIT = ['engineer', 'admin'];

export const BUILTIN_ROLE_CODES = [...OFFICE, 'foreman'];

const roleLimits = {
  '/shop/my-day': ['foreman', 'admin'],
  '/dashboard': OFFICE, '/progress': OFFICE, '/headcount': OFFICE,
  '/daily-headcount': OFFICE, '/timesheet': OFFICE, '/concrete': OFFICE, '/rebar': OFFICE,
  '/reports-center': OFFICE, '/phase2': OFFICE,
  '/refs': EDIT, '/import': EDIT, '/users': ['admin'], '/audit': ['admin'],
};

export function canOpenBuiltin(role, rules, path) {
  const normalized = path.toLowerCase().replace(/\/+$/, '');
  const family = /^\/(reports|facts)\//.test(normalized) ? normalized.split('/').slice(0, 2).join('/') : normalized;
  if (family === '/profile') return true;
  return BUILTIN_ROLE_CODES.includes(role) && (!roleLimits[family] || roleLimits[family].includes(role))
    && rules?.[family] !== 'closed';
}
