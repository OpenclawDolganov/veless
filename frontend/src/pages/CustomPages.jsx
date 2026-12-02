import React, { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { del, errText, get, post, put } from '../api';
import { Area, Btn, Card, DateInput, Field, Input, Kpi, Loading, Notice, PageHeader, Select, Table } from '../components/ui';
import { useApp, useLoad, useToast } from '../store';

const types = {
  text: 'Текст', link: 'Ссылка на штатный экран',
  'staffing-kpi': 'Карточки численности', 'staffing-table': 'Таблица по сменам',
};
const example = { day: { date: 'Демо', people: 24, submitted: 3 },
  night: { date: 'Демо', people: 18, submitted: 2 } };
const newPage = () => ({ slug: '', draft: { title: '', blocks: [] }, revision: null, published: null });

function PageBlocks({ content, staffing, preview = false }) {
  const rows = staffing ? [
    { id: 'day', shift: 'Дневная', ...staffing.day },
    { id: 'night', shift: 'Ночная', ...staffing.night },
  ] : [];
  return content.blocks.map((block, index) => (
    <Card key={index} title={block.title}>
      {block.type === 'text' && <p style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{block.text}</p>}
      {block.type === 'link' && (preview ? <span>{block.target}</span> : <Link to={block.target}>Открыть раздел</Link>)}
      {block.type === 'staffing-kpi' && <div className="grid cols-2">
        {rows.map((row) => <Kpi key={row.id} label={row.shift} value={row.people} sub={row.date} />)}
      </div>}
      {block.type === 'staffing-table' && <Table rows={rows}
        columns={[{ key: 'shift', title: 'Смена' }, { key: 'date', title: 'Дата' },
          { key: 'people', title: 'Вышло' }, { key: 'submitted', title: 'Подано перекличек' }]} />}
    </Card>
  ));
}

export function CustomPageIndex() {
  const { access } = useApp();
  return <><PageHeader title="Настраиваемые страницы" />
    <Card>{access?.pages?.length ? <ul>{access.pages.map(({ slug, title }) =>
      <li key={slug}><Link to={`/pages/${slug}`}>{title}</Link></li>)}</ul> : <p>Нет доступных страниц.</p>}</Card>
  </>;
}

export function CustomPageView() {
  const { slug } = useParams();
  const { token } = useApp();
  return <PublishedPage key={`${token}:${slug}`} slug={slug} />;
}

function PublishedPage({ slug }) {
  const [day, setDay] = useState('');
  const [result, setResult] = useState(null);
  useEffect(() => {
    let active = true;
    let inFlight = false;
    const load = async () => {
      if (inFlight || !active) return;
      inFlight = true;
      try {
        const data = await get(`/api/pages/${encodeURIComponent(slug)}`, { on_date: day });
        if (active) setResult({ day, data });
      } catch (error) {
        if (active) setResult({ day, error });
      } finally {
        inFlight = false;
      }
    };
    // Keep the view and its permissions fresh while this page is open.
    load();
    const timer = setInterval(load, 15000);
    window.addEventListener('focus', load);
    return () => { active = false; clearInterval(timer); window.removeEventListener('focus', load); };
  }, [day, slug]);
  if (!result || result.day !== day) return <Loading />;
  if (result.error) return <Notice kind="err" title="Страница недоступна">{errText(result.error)}</Notice>;
  const { content, staffing } = result.data;
  return <>
    <PageHeader title={content.title} right={staffing && <Field label="Дата сводки">
      <DateInput value={day || staffing.day.date} onChange={(e) => setDay(e.target.value)} />
    </Field>} />
    <PageBlocks content={content} staffing={staffing} />
  </>;
}

export function PageBuilder() {
  const app = useApp();
  const { toast } = useToast();
  const catalog = useLoad(() => get('/api/admin/pages'));
  const [form, setForm] = useState(null);
  const [busy, setBusy] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [preview, setPreview] = useState(false);
  const [type, setType] = useState('text');
  const [error, setError] = useState('');
  const savedSlug = form?.revision ? form.slug : null;
  const versions = useLoad(() => savedSlug ? get(`/api/admin/pages/${savedSlug}/history`) : [], [savedSlug, form?.published]);
  const choose = (value) => {
    if (dirty && !window.confirm('Есть несохранённые изменения. Открыть другую страницу?')) return;
    setForm(value); setDirty(false); setPreview(false); setError('');
  };
  const change = (draft) => {
    setDirty(true);
    setForm((old) => ({ ...old, draft: { ...old.draft, ...draft } }));
  };
  const modify = (index, properties) => change({
    blocks: form.draft.blocks.map((block, i) => i === index ? { ...block, ...properties } : block),
  });
  const move = (index, offset) => {
    const blocks = [...form.draft.blocks];
    [blocks[index], blocks[index + offset]] = [blocks[index + offset], blocks[index]];
    change({ blocks });
  };
  const add = () => change({ blocks: [...form.draft.blocks, {
    type, title: types[type], ...(type === 'text' ? { text: '' } : type === 'link' ? { target: '/daily-headcount' } : {}),
  }] });
  const run = async (operation, message) => {
    setBusy(true); setError('');
    try {
      setForm(await operation()); setDirty(false);
      catalog.reload(); app.refreshAccess(); toast(message, 'ok');
    } catch (e) { setError(errText(e)); } finally { setBusy(false); }
  };
  const save = (event) => {
    event.preventDefault();
    return run(() => form.revision
      ? put(`/api/admin/pages/${form.slug}`, { ...form.draft, revision: form.revision })
      : post('/api/admin/pages', { ...form.draft, slug: form.slug }), 'Черновик сохранён');
  };
  const publish = (version) => run(() => post(`/api/admin/pages/${form.slug}/publication`,
    { revision: form.revision, version }), version ? 'Версия восстановлена' : 'Страница опубликована');
  const unpublish = () => run(() => del(`/api/admin/pages/${form.slug}/publication?revision=${form.revision}`),
    'Страница снята с публикации');
  return <>
    <PageHeader title="Конструктор страниц" subtitle="Собирайте страницы из готовых блоков."
      right={<Btn kind="primary" disabled={busy} onClick={() => choose(newPage())}>Новая страница</Btn>} />
    {catalog.error && <Notice kind="err">{errText(catalog.error)}</Notice>}
    {!catalog.data && catalog.loading && <Loading />}
    {catalog.data && <Card title="Созданные страницы" flat
      subtitle="Выберите страницу, чтобы изменить её черновик и опубликовать изменения.">
      <Table rowKey="slug" rows={catalog.data.pages} empty="Пока нет созданных страниц" columns={[
        { key: 'title', title: 'Страница', render: (page) => page.draft.title },
        { key: 'slug', title: 'Адрес', render: (page) => `/pages/${page.slug}` },
        { key: 'published', title: 'Статус', render: (page) => page.published ? 'Опубликована' : 'Черновик' },
        { key: 'actions', title: '', render: (page) => (
          <Btn sm disabled={busy} aria-label={`Редактировать страницу «${page.draft.title}»`}
            onClick={() => choose(page)}>Редактировать</Btn>
        ) },
      ]} />
    </Card>}
    {form && catalog.data && <>
      <form onSubmit={save}>
        <Card title={form.revision ? 'Черновик страницы' : 'Новая страница'}>
          {error && <Notice kind="err">{error}</Notice>}
          <div className="grid cols-2">
            <Field label="Адрес страницы" hint="Латиница, цифры и дефис">
              <Input required pattern="[a-z][a-z0-9\-]{1,47}" readOnly={!!form.revision} value={form.slug}
                onChange={(e) => { setDirty(true); setForm({ ...form, slug: e.target.value }); }} />
            </Field>
            <Field label="Название страницы">
              <Input required maxLength={100} value={form.draft.title}
                onChange={(e) => change({ title: e.target.value })} />
            </Field>
          </div>
          {form.draft.blocks.map((block, index) => <Card key={index} title={`${index + 1}. ${types[block.type]}`} flat
            right={<>
              <Btn sm disabled={index === 0 || busy} onClick={() => move(index, -1)}>Вверх</Btn>
              <Btn sm disabled={index === form.draft.blocks.length - 1 || busy}
                onClick={() => move(index, 1)}>Вниз</Btn>
              <Btn sm disabled={busy} onClick={() => change({
                blocks: form.draft.blocks.filter((_, i) => i !== index),
              })}>Убрать блок</Btn>
            </>}>
              <Field label="Заголовок блока"><Input required maxLength={100} value={block.title}
                onChange={(e) => modify(index, { title: e.target.value })} /></Field>
              {block.type === 'text' && <Field label="Текст блока"><Area required maxLength={4000} value={block.text}
                onChange={(e) => modify(index, { text: e.target.value })} /></Field>}
              {block.type === 'link' && <Field label="Раздел"><Select value={block.target}
                onChange={(e) => modify(index, { target: e.target.value })}>
                {Object.entries(catalog.data.links).map(([path, title]) => <option key={path} value={path}>{title}</option>)}
              </Select></Field>}
          </Card>)}
          <div className="btn-row">
            <Select aria-label="Тип блока" value={type} onChange={(e) => setType(e.target.value)} style={{ width: 'auto' }}>
              {Object.entries(types).map(([code, title]) => <option key={code} value={code}>{title}</option>)}
            </Select>
            <Btn disabled={busy || form.draft.blocks.length >= 20} onClick={add}>Добавить блок</Btn>
          </div>
          <hr />
          <div className="btn-row">
            <Btn kind="primary" type="submit" busy={busy}>Сохранить черновик</Btn>
            <Btn onClick={() => setPreview(!preview)}>{preview ? 'Закрыть предпросмотр' : 'Предпросмотр'}</Btn>
          </div>
        </Card>
      </form>
      {preview && <Card title={form.draft.title || 'Предпросмотр'} subtitle="Показатели в предпросмотре — демонстрационные.">
        <PageBlocks content={form.draft} staffing={example} preview />
      </Card>}
      {form.revision && <Card title="Публикация" subtitle={form.published ? `Опубликована версия ${form.published}` : 'Страница не опубликована'}>
        <p>Назначьте доступ в разделе <Link to="/admin/access">«Роли и доступ»</Link>.</p>
        <div className="btn-row">
          <Btn kind="primary" disabled={dirty || busy || !form.draft.blocks.length} onClick={() => publish()}>Опубликовать</Btn>
          {form.published && <Btn disabled={dirty || busy} onClick={unpublish}>Снять с публикации</Btn>}
          {form.published && <Link to={`/pages/${form.slug}`}>Открыть страницу</Link>}
        </div>
        {versions.error && <Notice kind="err">{errText(versions.error)}</Notice>}
        {!!versions.data?.length && <ul>{versions.data.map((version) => <li key={version.number}>
          Версия {version.number} · {version.content.title}{' '}
          <Btn sm disabled={dirty || busy || version.number === form.published}
            onClick={() => publish(version.number)}>Восстановить</Btn>
        </li>)}</ul>}
      </Card>}
    </>}
  </>;
}
