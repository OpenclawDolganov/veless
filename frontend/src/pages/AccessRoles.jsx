import React, { useState } from 'react';
import { del, errText, get, post, put } from '../api';
import { Btn, Card, Check, Field, Input, Loading, Notice, PageHeader, Select } from '../components/ui';
import { useApp, useLoad, useToast } from '../store';
import { canStartOn, rolePageAccess } from '../pageAccess';

const emptyRole = () => ({ code: '', title: '', permissions: [], page_modes: {}, base_role: null, work_mode: 'office', start_page: null, revision: null });

export default function AccessRoles() {
  const app = useApp();
  const { toast } = useToast();
  const catalog = useLoad(() => get('/api/admin/access/roles'));
  const [form, setForm] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const choose = (value) => { setForm(value); setError(''); };
  const save = async (event) => {
    event.preventDefault();
    setBusy(true);
    setError('');
    const { code, revision, title, permissions, page_modes, start_page, work_mode, base_role } = form;
    const settings = { title, permissions, page_modes, start_page, work_mode, base_role };
    try {
      const saved = revision === null
        ? await post('/api/admin/access/roles', { code, ...settings })
        : await put(`/api/admin/access/roles/${code}`, { revision, ...settings });
      choose(saved);
      catalog.reload();
      app.refreshAccess();
      toast('Роль сохранена', 'ok');
    } catch (e) { setError(errText(e)); } finally { setBusy(false); }
  };
  const remove = async () => {
    if (!window.confirm(`Удалить роль «${form.title}»? Код роли нельзя будет использовать повторно.`)) return;
    setBusy(true);
    setError('');
    try {
      await del(`/api/admin/access/roles/${encodeURIComponent(form.code)}?revision=${form.revision}`);
      choose(null);
      await catalog.reload();
      app.refreshAccess();
      toast('Роль удалена', 'ok');
    } catch (e) { setError(errText(e)); } finally { setBusy(false); }
  };
  const setMode = (page, mode) => setForm((old) => {
    return {
      ...old,
      page_modes: { ...old.page_modes, [page]: mode === 'open' ? 'menu' : 'closed' },
      start_page: mode === 'closed' && old.start_page === page ? null : old.start_page,
    };
  });
  const published = catalog.data?.published_blocks;
  const togglePermission = (code, allowed) => setForm((old) => {
    const next = {
      ...old, permissions: allowed ? [...old.permissions, code] : old.permissions.filter((p) => p !== code),
    };
    if (old.start_page && canStartOn(old, old.start_page, published)
      && !canStartOn(next, old.start_page, published)) next.start_page = null;
    return next;
  });
  const pages = Object.entries(catalog.data?.pages || {});
  const startPages = form ? [['/profile', 'Профиль'], ...pages].filter(([path]) => canStartOn(form, path, published)) : [];
  const unavailableStart = form?.start_page && !startPages.some(([path]) => path === form.start_page);
  return <>
    <PageHeader title="Роли и доступ" subtitle="Настройте права на данные и доступ к страницам."
      right={<Btn kind="primary" onClick={() => choose(emptyRole())}>Новая роль</Btn>} />
    {catalog.error && <Notice kind="err">{errText(catalog.error)}</Notice>}
    {!catalog.data && catalog.loading && <Loading />}
    {catalog.data && <Card title="Роли" flat>
      <div className="btn-row">
        {catalog.data.roles.map((role) => <Btn key={role.code} disabled={busy} onClick={() => choose(role)}>
          {role.title} ({role.users})
        </Btn>)}
      </div>
    </Card>}
    {form && catalog.data && <form onSubmit={save}>
      <Card title={form.revision ? 'Настройки роли' : 'Новая роль'}>
        {error && <Notice kind="err">{error}</Notice>}
        <div className="grid cols-2">
          <Field label="Код роли" hint="От 2 до 16 знаков: начните с латинской буквы. Можно использовать цифры и дефис. Код сохраняется строчными буквами.">
            <Input required pattern="[A-Za-z][A-Za-z0-9\-]{1,15}" value={form.code}
              readOnly={form.revision !== null} onChange={(e) => setForm({ ...form, code: e.target.value })} />
          </Field>
          <Field label="Название роли">
            <Input required maxLength={100} value={form.title}
              onChange={(e) => setForm({ ...form, title: e.target.value })} />
          </Field>
        </div>
        <Field label="Рабочий режим"
          hint={form.builtin ? 'У встроенной роли режим задан системой.'
            : 'Прораб работает со своими сменными отчётами. Офис просматривает отчёты в открытых разделах.'}>
          <Select disabled={form.builtin} value={form.work_mode || 'office'}
            onChange={(e) => setForm({ ...form, work_mode: e.target.value,
              base_role: e.target.value === 'foreman' ? 'foreman' : 'manager' })}>
            <option value="foreman">Прораб</option>
            <option value="office">Офис</option>
          </Select>
        </Field>
        <Field label="Базовая роль" hint="Определяет права на действия, сценарий помощника и уведомления. Список страниц задаёт меню; действия в API разрешены в полном объёме выбранной базы.">
          <Select required={form.revision === null} disabled={form.builtin} value={form.base_role || ''}
            onChange={(e) => setForm({ ...form, base_role: e.target.value || null,
              work_mode: e.target.value === 'foreman' ? 'foreman' : 'office' })}>
            <option value="" disabled={form.revision === null}>
              {form.revision === null ? 'Выберите базовую роль' : 'Только настроенные страницы'}
            </option>
            {Object.entries({ foreman: 'Прораб', engineer: 'Инженер', manager: 'Руководитель проекта', admin: 'Администратор' })
              .map(([code, title]) => <option key={code} value={code}>{title}</option>)}
          </Select>
        </Field>
        <h3>Права</h3>
        {Object.entries(catalog.data.permissions).map(([key, title]) => (
          <Check key={key} label={title} checked={form.permissions.includes(key)}
            onChange={(e) => togglePermission(key, e.target.checked)} />
        ))}
        <h3>Страницы</h3>
        <p className="muted small">Открытая страница показывает штатный экран. Права на изменение данных и на блоки с отдельными разрешениями проверяются отдельно.</p>
        <Field label="Стартовая страница после входа"
          hint="На выбор доступны открытые страницы, на которых этой роли виден штатный экран или опубликованные блоки.">
          <Select value={form.start_page || ''} onChange={(e) => setForm({ ...form, start_page: e.target.value || null })}>
            <option value="">Автоматически</option>
            {unavailableStart && <option value={form.start_page} disabled>
              {catalog.data.pages[form.start_page]} (сейчас недоступна)
            </option>}
            {startPages.map(([path, title]) => <option key={path} value={path}>{title}</option>)}
          </Select>
        </Field>
        <div className="grid cols-2">
          {pages.map(([path, title]) => <Field key={path} label={title}
            hint={rolePageAccess(form, path) === 'open' && !canStartOn(form, path, published)
              ? 'Для этой роли пока нет доступного содержимого.' : undefined}>
              <Select value={rolePageAccess(form, path)} onChange={(e) => setMode(path, e.target.value)}>
                <option value="open">Открыта</option>
                <option value="closed">Закрыта</option>
              </Select>
            </Field>)}
        </div>
        <div className="btn-row">
          <Btn type="submit" kind="primary" busy={busy}>Сохранить роль</Btn>
          {form.revision && form.code !== 'admin' && <Btn disabled={busy} onClick={() => {
            const copy = { ...form, code: '', title: `${form.title} (копия)`, revision: null, builtin: false };
            copy.page_modes = Object.fromEntries(pages.map(([path]) => [path, rolePageAccess(form, path) === 'open' ? 'menu' : 'closed']));
            if (copy.start_page && !canStartOn(copy, copy.start_page, published)) copy.start_page = null;
            choose(copy);
          }}>Копировать роль</Btn>}
          {form.revision && form.code !== 'admin' && <Btn disabled={busy} onClick={remove}>Удалить роль</Btn>}
          <Btn disabled={busy} onClick={() => choose(null)}>Закрыть редактор</Btn>
        </div>
      </Card>
    </form>}
  </>;
}
