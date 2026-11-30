import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import { errText, get, nf, upload } from '../api';
import { useLoad, useToast } from '../store';
import { Btn, Card, Check, Field, Input, Notice, Select, Table } from '../components/ui';

const BOOKS = [{ id: 'concrete', title: 'Бетон' }, { id: 'rebar', title: 'Арматура' }];
const UNMAPPED = {
  missing: 'Нет в дереве объекта', ambiguous: 'Шифр указан у нескольких альбомов',
  inactive: 'Нет действующей секции или ветки',
};
const STREAMS = {
  concrete_plan: 'Бетон: проект по РД',
  concrete_fact: 'Бетон: уложено по РД',
  rebar_plan: 'Арматура: проект по РД',
  rebar_install: 'Арматура: смонтировано',
  rebar_shop: 'Арматура: изготовлено',
};
const source = (r) => `«${r.sheet}», строка ${r.row_no}`;
const rowKey = (r) => `${r.stream}:${r.row_no}`;
const volume = (val, stream) => val == null ? '—'
  : `${nf(val, 3)} ${stream.startsWith('concrete') ? 'м³' : 'кг'}`;
const ISSUE_COLUMNS = [
  { key: 'sheet', title: 'Лист и строка', render: source },
  { key: 'code', title: 'Шифр из книги' },
  { key: 'position', title: 'Позиция' },
  { key: 'message', title: 'Причина' },
];

function List({ title, rows, columns, keyFor }) {
  const [page, setPage] = useState(0);
  const max = Math.ceil(rows.length / 50);
  if (!rows.length) return null;
  return <Card title={title} flat>
    <Table compact rows={rows.slice(page * 50, page * 50 + 50)} columns={columns} rowKey={keyFor} />
    {max > 1 && <Pages page={page} pages={max} setPage={setPage} />}
  </Card>;
}

function Pages({ page, pages, setPage }) {
  return <div className="btn-row">
    <Btn sm disabled={page === 0} onClick={() => setPage(page - 1)}>Назад</Btn>
    <span>Страница {page + 1} из {pages}</span>
    <Btn sm disabled={page + 1 >= pages} onClick={() => setPage(page + 1)}>Далее</Btn>
  </div>;
}

function Confirmed({ siteId, kind }) {
  const [page, setPage] = useState(0);
  const [album, setAlbum] = useState('');
  const [stream, setStream] = useState('');
  const tree = useLoad(() => get('/api/work-places', { site_id: siteId, with_stats: false }), [siteId]);
  const journal = useLoad(() => get('/api/imports/history', {
    site_id: siteId, kind, offset: page * 50, album_id: album || undefined, stream: stream || undefined,
  }), [siteId, kind, page, album, stream]);
  if (journal.error) return <Notice kind="err">{errText(journal.error)}</Notice>;
  if (!journal.data?.batch) return null;
  const { batch, count, rows } = journal.data;
  return <Card title="Подтверждённая книга" subtitle={`${batch.filename} · версия ${batch.revision}`}>
    <div className="filters">
      <Field label="Альбом РД">
        <Select value={album} placeholder="Все альбомы"
          options={(tree.data?.albums || []).map((a) => ({ id: a.id, title: `${a.code} · ${a.section || 'без секции'}` }))}
          onChange={(e) => { setAlbum(e.target.value); setPage(0); }} />
      </Field>
      <Field label="Лист книги">
        <Select value={stream} placeholder="Все листы"
          options={Object.keys(STREAMS).filter((s) => s.startsWith(kind)).map((s) => ({ id: s, title: STREAMS[s] }))}
          onChange={(e) => { setStream(e.target.value); setPage(0); }} />
      </Field>
    </div>
    <Table compact rows={rows} rowKey={rowKey} empty="Нет записей по выбранным фильтрам" columns={[
      { key: 'source', title: 'Лист и строка', render: source },
      { key: 'date', title: 'Дата' },
      { key: 'path', title: 'Место в дереве' },
      { key: 'position', title: 'Позиция', render: (r) => r.details.position },
      { key: 'amount', title: 'Объём / масса', render: (r) => r.stream.endsWith('_plan') && r.details.plan == null
        ? 'Проект не указан' : volume(r.amount, r.stream) },
      { key: 'delivery', title: 'По накладным', render: (r) => volume(r.details.delivery, r.stream) },
      { key: 'status', title: 'В своде дерева', render: (r) =>
        !r.active ? 'Ветка неактивна' : r.web_overlap ? 'Пересечение с веб‑учётом'
          : r.date && r.details.plan_row == null ? 'Учтено без строки «Свода»' : 'Учтено' },
    ]} />
    {count > 50 && <Pages page={page} pages={Math.ceil(count / 50)} setPage={setPage} />}
    <List title={`Исключено при загрузке: ${batch.issues.length}`} rows={batch.issues}
      columns={ISSUE_COLUMNS} keyFor={rowKey} />
  </Card>;
}

export default function ExcelHistory() {
  const { toast } = useToast();
  const sites = useLoad(async () => {
    const data = await get('/api/imports/history/sites');
    if (!Array.isArray(data?.items)) throw new Error('Сервер вернул неожиданный ответ.');
    return data.items;
  }, []);
  const [site, setSite] = useState('');
  const [kind, setKind] = useState('concrete');
  const [file, setFile] = useState(null);
  const [checkedBook, setCheckedBook] = useState(null);
  const [failure, setFailure] = useState(null);
  const [accept, setAccept] = useState(false);
  const [busy, setBusy] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const choices = sites.data || [];
  const selected = choices.find((item) => String(item.id) === site);
  const siteId = !sites.error && (choices.length === 1 ? choices[0].id : selected?.id);
  const preview = checkedBook && checkedBook.siteId === siteId ? checkedBook.data : null;

  const reset = () => { setCheckedBook(null); setAccept(false); setFailure(null); };
  async function run(apply) {
    setBusy(true);
    try {
      const params = { site_id: siteId, kind };
      if (apply) {
        const result = await upload('/api/imports/history/apply', file,
          { ...params, token: preview.token, accept_issues: accept, confirm_mapping: accept });
        setRefresh((r) => r + 1);
        reset();
        toast(result.unchanged ? 'Эта версия уже загружена' : `Загружена версия ${result.revision}`, 'ok');
      } else {
        reset();
        setCheckedBook({ siteId, data: await upload('/api/imports/history/preview', file, params) });
      }
    } catch (e) {
      reset();
      setFailure(errText(e));
    } finally {
      setBusy(false);
    }
  }
  return <>
    <Card title="История строительства">
      <p>Загрузите полную книгу с планом и журналами. Секция определяется по альбому РД в <Link to="/structure">дереве объекта</Link>.
        Если шифр не распознан, сначала добавьте альбом или укажите прежний шифр в его карточке.</p>
      <div className="filters">
        {choices.length > 1 && !sites.error && <Field label="Объект">
          <Select disabled={busy || sites.loading} value={siteId || ''} options={choices} titleKey="name"
            placeholder="Выберите объект" onChange={(e) => { setSite(e.target.value); reset(); }} />
        </Field>}
        <Field label="Тип книги">
          <Select disabled={busy} value={kind} options={BOOKS} onChange={(e) => { setKind(e.target.value); reset(); }} />
        </Field>
        <Field label="Книга истории XLSX (до 12 МБ)" className="grow">
          <Input type="file" accept=".xlsx" disabled={busy} onChange={(e) => { setFile(e.target.files[0]); reset(); }} />
        </Field>
        <Btn kind="primary" busy={busy} disabled={sites.loading || !siteId || !file} onClick={() => run(false)}>Проверить книгу</Btn>
      </div>
      {sites.loading && <p className="small muted" role="status">Проверяем доступность объекта…</p>}
      {!sites.loading && (sites.error || !choices.length) && (
        <Notice kind={sites.error ? 'err' : 'warn'} title={sites.error ? 'Не удалось загрузить объекты для импорта' : 'Нет активного объекта'}>
          {sites.error ? errText(sites.error) : 'Попросите администратора проверить, что объект в приложении активен.'}{' '}
          <Btn sm onClick={() => { reset(); sites.reload(); }}>Проверить снова</Btn>
        </Notice>
      )}
      {failure && <Notice kind="err" title="Не удалось обработать книгу">{failure}</Notice>}
    </Card>
    {preview && <Card title="Предпросмотр истории" subtitle="На этом шаге данные не записываются">
      {preview.unchanged && <Notice kind="ok">Эта версия уже загружена.</Notice>}
      {!preview.unchanged && preview.previous && <Notice kind="warn" title={`Замена версии ${preview.previous}`}>
        Полная книга заменит только предыдущую загрузку этого типа: новых или изменённых строк {preview.added},
        удалённых или заменённых строк {preview.removed}. Данные веб‑учёта сохранятся.
      </Notice>}
      {!preview.can_apply && <Notice kind="err" title="В некоторых листах нет строк для загрузки">
        {Object.entries(preview.streams).filter(([stream, st]) => !st.accepted && (st.read || stream.endsWith('_plan')))
          .map(([stream]) => STREAMS[stream]).join('; ')}. Проверьте привязки и причины исключения строк ниже.
      </Notice>}
      <Table compact rows={Object.entries(preview.streams).map(([stream, v]) => ({ stream, ...v }))} rowKey="stream" columns={[
        { key: 'stream', title: 'Данные', render: (r) => STREAMS[r.stream] },
        { key: 'dates', title: 'Период журнала', render: (r) => r.first_day ? `${r.first_day} — ${r.last_day}` : '—' },
        { key: 'counts', title: 'Готово / прочитано', render: (r) => `${r.accepted} / ${r.read}` },
        { key: 'raw_amount', title: 'В файле', render: (r) => volume(r.raw_amount, r.stream) },
        { key: 'declared', title: 'Итог «Свода»', render: (r) => volume(preview.declared[r.stream], r.stream) },
        { key: 'amount', title: 'Готово к загрузке', render: (r) => volume(r.amount, r.stream) },
        { key: 'missing_plan', title: 'Пробелы в проекте', render: (r) => r.missing_plan
          ? `Без объёма: ${r.missing_plan}` : r.without_plan_row ? `Факт без строки «Свода»: ${r.without_plan_row}` : '—' },
        { key: 'overlap', title: 'Пересечения с вебом', render: (r) =>
          r.web_overlap ? `${r.web_overlap} строк · ${volume(r.overlap_amount, r.stream)}` : '—' },
      ]} />
      {preview.unmapped?.length > 0 && <>
        <Notice kind="warn">Добавьте недостающие альбомы в нужные секции <Link to="/structure">дерева объекта</Link>
          или укажите прежний шифр. Затем проверьте книгу снова.</Notice>
        <List key={`${preview.token}-unmapped`} title="Шифры без привязки" rows={preview.unmapped}
          keyFor={(r) => r.code} columns={[
            { key: 'code', title: 'Шифр' },
            { key: 'reason', title: 'Причина', render: (r) => UNMAPPED[r.reason] },
            { key: 'rows', title: 'Строк' },
          ]} />
      </>}
      <List key={`${preview.token}-mapping`} title="Проверьте соответствие шифров альбомам и секциям" rows={preview.mapping}
        keyFor={(r) => `${r.code}:${r.album_id}`} columns={[
          { key: 'code', title: 'Шифр из книги', render: (r) => r.former ? `${r.code} (прежний)` : r.code },
          { key: 'path', title: 'Ветка и текущий шифр' },
          { key: 'name', title: 'Название альбома' },
          { key: 'rows', title: 'Строк' },
        ]} />
      <List key={preview.token} title="Сверка по альбомам и месяцам" rows={preview.groups}
        keyFor={(r) => `${r.album_id}:${r.stream}:${r.month}`} columns={[
          { key: 'path', title: 'Место в дереве' },
          { key: 'month', title: 'Месяц' },
          { key: 'stream', title: 'Данные', render: (r) => STREAMS[r.stream] },
          { key: 'amount', title: 'Готово к загрузке', render: (r) => volume(r.amount, r.stream) },
        ]} />
      <List key={`${preview.token}-issues`} title={`Спорные строки: ${preview.issues.length}`} rows={preview.issues}
        columns={ISSUE_COLUMNS} keyFor={rowKey} />
      {!preview.unchanged && preview.can_apply && siteId && !sites.loading && <>
        <Check checked={accept} disabled={busy} onChange={(e) => setAccept(e.target.checked)}
          label={preview.issues.length
            ? 'Сверил альбомы и секции. Подтверждаю загрузку без спорных строк'
            : 'Сверил альбомы и секции. Подтверждаю загрузку книги'} />
        <div className="btn-row">
          <Btn kind="primary" busy={busy} disabled={!accept} onClick={() => run(true)}>Подтвердить загрузку</Btn>
        </div>
      </>}
      <p className="small muted">При совпадении даты и места в итог дерева попадает веб‑факт.
        Строка Excel остаётся в журнале. После загрузки проект, выполнение и остаток можно посмотреть
        в <Link to="/structure">дереве объекта</Link>, а детализацию — в карточке альбома.</p>
    </Card>}
    {siteId && <Confirmed key={`${siteId}-${kind}-${refresh}`} siteId={siteId} kind={kind} />}
  </>;
}
