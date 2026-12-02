/* Каркас приложения: боковое меню по ролям, верхняя панель (связь, очередь,
 * уведомления, тема, режим, язык), нижняя навигация для телефона. */
import React, { useCallback, useEffect, useState } from 'react';
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom';
import { get, post, isOffline, onOfflineChange, dt } from '../api';
import { useApp } from '../store';
import { ICON, navigationGroups } from '../navigation';
import { useI18n } from '../i18n';
import { Btn, Modal, Badge, cx } from './ui';
import { flushQueue, listQueue, removeItem, retryItem, clearQueue } from '../offline/queue';


import AssistantCard from './AssistantCard.jsx';

export function NavGroup({ groups }) {
  const { t } = useI18n();
  return (
    <nav className="nav">
      {groups.map((g) => (
        <div key={g.title}>
          <div className="nav-group">{t(g.title)}</div>
          {g.items.map((it) => (
            <NavLink key={it.to} to={it.to} className={({ isActive }) => cx(isActive && 'active')}>
              <span className="ico" aria-hidden="true">{it.ico}</span>{it.label || t(it.t)}
            </NavLink>
          ))}
        </div>
      ))}
    </nav>
  );
}

function QueuePanel({ open, onClose, onChanged }) {
  const { t } = useI18n();
  const [items, setItems] = useState([]);
  const [busy, setBusy] = useState(false);
  const refresh = useCallback(async () => setItems(await listQueue()), []);
  useEffect(() => { if (open) refresh(); }, [open, refresh]);

  const sync = async () => {
    setBusy(true);
    const r = await flushQueue();
    setBusy(false);
    await refresh();
    onChanged && onChanged();
    if (r.offline) alert('Нет связи — очередь останется на устройстве');
    else alert(`Отправлено: ${r.sent}${r.failed ? `, с ошибками: ${r.failed}` : ''}`);
  };

  return (
    <Modal open={open} onClose={onClose} title={t('common.queue')} narrow
      footer={(
        <>
          <Btn kind="ghost" onClick={async () => { await clearQueue(); refresh(); onChanged && onChanged(); }}>
            Очистить
          </Btn>
          <Btn kind="primary" busy={busy} onClick={sync}>{t('common.syncnow')}</Btn>
        </>
      )}>
      {!items.length && <div className="empty">Очередь пуста — все данные на сервере</div>}
      {items.map((it) => (
        <div className="queue-item" key={it.id}>
          <div style={{ flex: 1, minWidth: 0 }}>
            <div className="small" style={{ fontWeight: 600 }}>{it.title}</div>
            <div className="tiny muted">{dt(it.created)} · {it.method} {it.path}</div>
            {it.error && <div className="tiny" style={{ color: 'var(--err)' }}>Ошибка: {it.error}</div>}
          </div>
          {it.error && <Btn sm onClick={async () => { await retryItem(it.id); refresh(); }}>Повторить</Btn>}
          <Btn sm kind="ghost" onClick={async () => { await removeItem(it.id); refresh(); onChanged && onChanged(); }}>✕</Btn>
        </div>
      ))}
    </Modal>
  );
}

function NotificationsPanel({ open, onClose }) {
  const [items, setItems] = useState([]);
  const [unread, setUnread] = useState(0);
  const load = useCallback(async () => {
    try {
      const d = await get('/api/auth/notifications', { limit: 50 });
      setItems(d.items || []);
      setUnread(d.unread || 0);
    } catch { /* нет связи */ }
  }, []);
  useEffect(() => { if (open) load(); }, [open, load]);
  const nav = useNavigate();
  return (
    <Modal open={open} onClose={onClose} title={`Уведомления${unread ? ` (${unread})` : ''}`}
      footer={(
        <Btn kind="ghost" onClick={async () => { await post('/api/auth/notifications/read-all', {}); load(); }}>
          Прочитаны все
        </Btn>
      )}>
      {!items.length && <div className="empty">Уведомлений нет</div>}
      {items.map((n) => (
        <div key={n.id} className="queue-item" style={{ alignItems: 'flex-start' }}>
          <div style={{ flex: 1 }}>
            <div className="small" style={{ fontWeight: n.is_read ? 400 : 650 }}>{n.title}</div>
            {n.body && <div className="tiny muted">{n.body}</div>}
            <div className="tiny muted">{dt(n.created_at)}</div>
          </div>
          {n.link && <Btn sm onClick={() => { onClose(); nav(n.link); }}>Открыть</Btn>}
        </div>
      ))}
    </Modal>
  );
}

export default function Layout() {
  const app = useApp();
  const { t, lang, setLang } = useI18n();
  const [offline, setOffline] = useState(isOffline());
  const [queueOpen, setQueueOpen] = useState(false);
  const [notifOpen, setNotifOpen] = useState(false);
  const [unread, setUnread] = useState(0);
  const loc = useLocation();

  useEffect(() => onOfflineChange(setOffline), []);
  useEffect(() => {
    if (!app.baseRole) return undefined;
    let alive = true;
    const load = () => get('/api/auth/notifications', { unread_only: true, limit: 1 })
      .then((d) => { if (alive) setUnread(d.unread || 0); }).catch(() => {});
    load();
    const id = setInterval(load, 60000);
    return () => { alive = false; clearInterval(id); };
  }, [loc.pathname, app.baseRole]);

  const groups = navigationGroups({
    role: app.role, baseRole: app.baseRole, code: app.user?.code, builtin: app.builtin, foreman: app.can.foreman,
    rules: app.access?.page_modes, labels: app.access?.labels,
  });
  const dynamic = app.access?.pages || [];
  const more = { to: '/pages', label: 'Страницы', ico: ICON.refs };
  const mobile = (groups[0]?.items || []).slice(0, dynamic.length ? 3 : 4);
  if (dynamic.length) {
    groups.push({ title: 'Настраиваемые страницы', items: dynamic.map(({ slug, title }) =>
      ({ to: `/pages/${slug}`, label: title, ico: ICON.refs })) });
    mobile.push(more);
  }

  return (
    <div className="app">
      <aside className="sidebar">
        <div className="brand">
          <img className="brand-logo" src="/logo.svg" alt={t('app.name')} />
          <div className="tiny muted">ОП Горно-Алтайск · Аэропорт</div>
        </div>
        <NavGroup groups={groups} />
        <div style={{ marginTop: 'auto', padding: 10 }}>
          <NavLink to="/profile" className={({ isActive }) => cx(isActive && 'active')}>
            <span aria-hidden="true" style={{ marginRight: 8 }}>{ICON.profile}</span>{t('nav.profile')}
          </NavLink>
          <button type="button" className="btn sm ghost block" style={{ marginTop: 8 }} onClick={app.logout}>
            {t('nav.logout')}
          </button>
        </div>
      </aside>

      <div className="main">
        <header className="topbar">
          <div className="obj">
            <b>{app.user ? app.user.full_name || app.user.username : ''}</b>
            {app.user?.position?.trim() && <small className="muted">{app.user.position}</small>}
          </div>
          <div className="spacer" />
          <span className={cx('offline-dot', offline && 'off')} title={offline ? t('common.offline') : t('common.online')} />
          {app.baseRole && <button type="button" className="btn sm ghost" onClick={() => setQueueOpen(true)}
            title={t('common.queue')}>
            ⇅ {app.queue > 0 && <Badge kind="warn">{app.queue}</Badge>}
          </button>}
          {app.baseRole && <button type="button" className="btn sm ghost" onClick={() => setNotifOpen(true)} title={t('nav.notifications')}>
            {ICON.bell}{unread > 0 && <Badge kind="err">{unread}</Badge>}
          </button>}
          <select value={lang} onChange={(e) => setLang(e.target.value)} className="sm"
            style={{ width: 'auto', padding: '4px 6px' }} aria-label={t('common.language')}>
            {['ru', 'sr', 'kk', 'uz', 'tg', 'ky'].map((c) => <option key={c} value={c}>{c.toUpperCase()}</option>)}
          </select>
          <button type="button" className="btn sm ghost" onClick={app.toggleTheme}
            title={t('common.theme')}>{app.theme === 'dark' ? '☀' : '☾'}</button>
          {!app.can.foreman && <button type="button" className="btn sm ghost"
            onClick={() => app.setUiMode(app.uiMode === 'simple' ? 'detailed' : 'simple')}
            title={app.uiMode === 'simple' ? t('common.detailed') : t('common.simple')}>
            {app.uiMode === 'simple' ? '▤' : '☰'}
          </button>}
        </header>

        {offline && (
          <div className="notice warn" style={{ margin: '10px 14px 0' }}>
            <b>{t('common.offline')}.</b> Факты и перекличка сохраняются на устройстве и уйдут на сервер
            автоматически ({app.queue} в очереди).
          </div>
        )}

        <main className="content">
          {app.baseRole && loc.pathname !== '/daily-headcount' && <AssistantCard />}
          <Outlet />
          {app.baseRole && loc.pathname === '/daily-headcount' && <AssistantCard />}
        </main>
      </div>

      <nav className="bottomnav">
        {mobile.map((it) => (
          <NavLink key={it.to} to={it.to} className={({ isActive }) => cx(isActive && 'active')}>
            <span className="ico" aria-hidden="true">{it.ico}</span>{it.label || t(it.t)}
          </NavLink>
        ))}
        <NavLink to="/profile" className={({ isActive }) => cx(isActive && 'active')}>
          <span className="ico" aria-hidden="true">{ICON.profile}</span>{t('nav.profile')}
        </NavLink>
      </nav>

      <QueuePanel open={queueOpen} onClose={() => setQueueOpen(false)} onChanged={app.refreshQueue} />
      <NotificationsPanel open={notifOpen} onClose={() => setNotifOpen(false)} />
    </div>
  );
}
