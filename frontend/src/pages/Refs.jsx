/* Справочники (этап 2): каталог, поиск, CRUD. Используемые записи не удаляются,
 * а деактивируются (сервер отвечает 409 с пояснением). Доступ — инженер ПТО и администратор. */
import React, { useEffect, useMemo, useState } from 'react';
import { del, get, nf, patch, post, errText } from '../api';
import { useLoad, useToast } from '../store';
import { useRefs } from '../data';
import {
  Badge, Btn, Card, Check, Field, Input, Kpi, Loading, Modal, Notice, Num, PageHeader,
  Pager, Select, Table,
} from '../components/ui';

const LABELS = {
  name: 'Название', code: 'Код', kind: 'Тип', inn: 'ИНН', contact: 'Контакт',
  is_active: 'Активна', is_hidden: 'Скрытые работы', is_rebar: 'Арматурные',
  is_concrete: 'Бетонные', is_shop: 'Цеховой вид', norm_hours: 'Норма часов',
  unit_id: 'Единица', material_type_id: 'Тип материала', organization_id: 'Организация',
  machinery_type_id: 'Тип техники', position_id: 'Должность', speciality_id: 'Специальность',
  diameter: 'Диаметр', grade: 'Класс', weight_per_meter: 'кг/м',
  plate_number: 'Гос. номер', model: 'Марка', inventory_number: 'Инвентарный номер',
  full_name: 'ФИО', personnel_number: 'Табельный номер', phone: 'Телефон', category: 'Категория',
};

const META = {
  organizations: { text: ['name', 'inn', 'kind', 'contact'], bool: ['is_active'] },
  positions: { text: ['name', 'kind'], bool: ['is_active'] },
  specialities: { text: ['name', 'code'], bool: ['is_active'] },
  units: { text: ['name', 'code'], bool: ['is_active'] },
  'work-types': {
    text: ['name', 'code', 'category'], num: ['norm_hours'],
    bool: ['is_hidden', 'is_rebar', 'is_concrete', 'is_active'], fk: { unit_id: 'units' },
  },
  'material-types': { text: ['name', 'grade'], num: ['diameter', 'weight_per_meter'], bool: ['is_rebar', 'is_active'] },
  materials: { text: ['name', 'code'], bool: ['is_active'], fk: { material_type_id: 'material-types', unit_id: 'units' } },
  'machinery-types': { text: ['name'], bool: ['is_active'] },
  machinery: {
    text: ['plate_number', 'model', 'inventory_number'], bool: ['is_active'],
    fk: { machinery_type_id: 'machinery-types', organization_id: 'organizations' },
  },
  workers: {
    text: ['full_name', 'personnel_number', 'phone'], bool: ['is_active'],
    fk: { position_id: 'positions', speciality_id: 'specialities', organization_id: 'organizations' },
  },
};

/* отображаемое имя FK в строке (сервер отдаёт и «человеческое» поле) */
const DISPLAY = {
  unit_id: 'unit', material_type_id: 'material_type', organization_id: 'organization',
  machinery_type_id: 'type', position_id: 'position', speciality_id: 'speciality',
};
const PAGE = 100;

export default function Refs() {
  const { toast } = useToast();
  const { refs, reload: reloadRefs } = useRefs();
  const catalog = useLoad(() => get('/api/refs/catalog'), []);
  const [resource, setResource] = useState('work-types');
  const [search, setSearch] = useState('');
  const [active, setActive] = useState('true');
  const [offset, setOffset] = useState(0);
  const [form, setForm] = useState(null);
  const [specId, setSpecId] = useState('');
  const [orgId, setOrgId] = useState('');
  const [extra, setExtra] = useState({});   // доп. справочники (типы техники)

  const meta = META[resource] || { text: [], bool: [] };

  const list = useLoad(() => get(`/api/refs/${resource}`, {
    search, limit: PAGE, offset,
    active: active === '' ? undefined : active === 'true',
    spec_id: resource === 'workers' && specId ? specId : undefined,
    organization_id: resource === 'workers' && orgId ? orgId : undefined,
  }), [resource, search, active, offset, specId, orgId]);

  /* догружаем справочники, нужные для FK-селектов, которых нет в общем хабе */
  useEffect(() => {
    const need = Object.values(meta.fk || {}).filter((r) => !['units', 'organizations', 'positions',
      'specialities', 'material-types'].includes(r));
    need.forEach((r) => {
      if (extra[r]) return;
      get(`/api/refs/${r}`, { limit: 500 }).then((d) => setExtra((p) => ({ ...p, [r]: d.items || [] })))
        .catch(() => setExtra((p) => ({ ...p, [r]: [] })));
    });
    // eslint-disable-next-line
  }, [resource]);

  const fkOptions = (r) => {
    if (r === 'units') return (refs && refs.units) || [];
    if (r === 'organizations') return (refs && refs.organizations) || [];
    if (r === 'positions') return (refs && refs.positions) || [];
    if (r === 'specialities') return (refs && refs.specialities) || [];
    if (r === 'material-types') return (refs && refs.materialTypes) || [];
    return extra[r] || [];
  };

  const columns = useMemo(() => {
    const cols = [{ key: 'id', title: 'ID', num: true }];
    (meta.text || []).forEach((f) => cols.push({ key: f, title: LABELS[f] || f, render: (r) => r[f] ?? '—' }));
    Object.entries(meta.fk || {}).forEach(([fk]) => cols.push({
      key: DISPLAY[fk] || fk, title: LABELS[fk] || fk, render: (r) => r[DISPLAY[fk] || fk] || '—',
    }));
    (meta.num || []).forEach((f) => cols.push({ key: f, title: LABELS[f] || f, num: true, render: (r) => (r[f] == null ? '—' : nf(r[f], 3)) }));
    (meta.bool || []).forEach((f) => cols.push({
      key: f, title: LABELS[f] || f,
      render: (r) => (r[f] ? <Badge kind={f === 'is_active' ? 'ok' : 'info'}>да</Badge> : <span className="muted">нет</span>),
    }));
    if (resource === 'workers') {
      cols.push({ key: 'source', title: 'Источник', cls: 'detailed', render: (r) => <Badge>{r.source}</Badge> });
    }
    if (list.data && list.data.can_edit) {
      cols.push({ key: 'act', title: '', render: (r) => (
        <span className="btn-row">
          <Btn sm onClick={() => setForm({ item: r })}>✎</Btn>
          <Btn sm kind="ghost" onClick={() => remove(r)}>✕</Btn>
        </span>
      ) });
    }
    return cols;
    // eslint-disable-next-line
  }, [meta, resource, list.data && list.data.can_edit]);

  const remove = async (row) => {
    const name = row.name || row.full_name || row.plate_number || `#${row.id}`;
    if (!window.confirm(`Удалить «${name}»? Если запись используется в данных — она будет деактивирована.`)) return;
    try { await del(`/api/refs/${resource}/${row.id}`); toast('Запись удалена', 'ok'); }
    catch (e) { toast(errText(e), e && e.status === 409 ? 'warn' : 'err', 9000); }
    list.reload(); catalog.reload(); reloadRefs();
  };

  const items = (list.data && list.data.items) || [];
  const canEdit = !!(list.data && list.data.can_edit);

  return (
    <div>
      <PageHeader title="Справочники" subtitle="Каталог нормативно-справочной информации объекта"
        right={(
          <>
            <Btn kind="ghost" icon="⟳" onClick={() => { list.reload(); catalog.reload(); }}>Обновить</Btn>
            {canEdit && <Btn kind="primary" icon="+" onClick={() => setForm({})}>Добавить запись</Btn>}
          </>
        )} />

      <div className="grid cols-4" style={{ marginBottom: 12 }}>
        <Kpi label="Справочников" value={(catalog.data && catalog.data.items || []).length} />
        <Kpi label="Текущий" value={(catalog.data && (catalog.data.items.find((c) => c.key === resource) || {}).title) || resource} />
        <Kpi label="Записей" value={list.data ? nf(list.data.total, 0) : '—'} sub={`показано ${items.length}`} />
        <Kpi label="Права" value={canEdit ? 'редактирование' : 'только просмотр'}
          kind={canEdit ? 'ok' : 'warn'} sub="инженер ПТО и администратор" />
      </div>

      <div className="grid cols-2" style={{ gridTemplateColumns: '300px 1fr' }}>
        <Card title="Каталог" flat>
          {catalog.loading ? <Loading /> : (
            <div className="stack">
              {(catalog.data && catalog.data.items || []).map((c) => (
                <button type="button" key={c.key} className="queue-item"
                  style={{
                    cursor: 'pointer', textAlign: 'left', width: '100%',
                    borderColor: c.key === resource ? 'var(--brand)' : undefined,
                    background: c.key === resource ? 'rgba(31,59,87,.10)' : undefined,
                  }}
                  onClick={() => { setResource(c.key); setOffset(0); setSearch(''); }}>
                  <div style={{ flex: 1 }}>
                    <div className="small" style={{ fontWeight: 650 }}>{c.title}</div>
                    <div className="tiny muted">{nf(c.count, 0)} записей · {c.key}</div>
                  </div>
                </button>
              ))}
            </div>
          )}
        </Card>

        <div className="stack">
          <Card title={(catalog.data && (catalog.data.items.find((c) => c.key === resource) || {}).title) || resource}
            subtitle={resource === 'workers'
              ? 'База сотрудников: 652 записи из импорта, быстрый подбор в бригаду'
              : 'Записи, используемые в фактах, отчётах и модулях'}
            flat>
            <div className="filters">
              <Field label="Поиск" className="grow">
                <Input value={search} onChange={(e) => { setSearch(e.target.value); setOffset(0); }}
                  placeholder="Начните вводить название…" />
              </Field>
              <Field label="Статус">
                <Select value={active} onChange={(e) => { setActive(e.target.value); setOffset(0); }}
                  options={[{ id: 'true', title: 'Только активные' }, { id: 'false', title: 'Только неактивные' },
                    { id: '', title: 'Все' }]} />
              </Field>
              {resource === 'workers' && refs && (
                <Field label="Специальность">
                  <Select value={specId} placeholder="Все"
                    onChange={(e) => { setSpecId(e.target.value); setOffset(0); }}>
                    {refs.specialities.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
                  </Select>
                </Field>
              )}
              {resource === 'workers' && refs && (
                <Field label="Организация">
                  <Select value={orgId} placeholder="Все"
                    onChange={(e) => { setOrgId(e.target.value); setOffset(0); }}>
                    {refs.organizations.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
                  </Select>
                </Field>
              )}
              <Btn onClick={() => list.reload()}>Применить</Btn>
            </div>

            {list.loading ? <Loading /> : (
              <>
                <Table compact rows={items} columns={columns} empty="Записей нет" />
                <Pager page={Math.floor(offset / PAGE) + 1}
                  pages={Math.max(1, Math.ceil(((list.data && list.data.total) || 0) / PAGE))}
                  total={list.data && list.data.total} onPage={(p) => setOffset((p - 1) * PAGE)} />
              </>
            )}
            {canEdit && (
              <div className="tiny muted" style={{ marginTop: 8 }}>
                Удаление записи, на которую есть данные, заменяется деактивацией (ответ 409 с пояснением) —
                история фактов и отчётов сохраняется.
              </div>
            )}
          </Card>
        </div>
      </div>

      {form && (
        <RefForm open resource={resource} meta={meta} item={form.item} fkOptions={fkOptions}
          onClose={() => setForm(null)}
          onSaved={() => { setForm(null); list.reload(); catalog.reload(); reloadRefs(); }} />
      )}
    </div>
  );
}

function RefForm({ open, onClose, onSaved, resource, meta, item, fkOptions }) {
  const { toast } = useToast();
  const initial = useMemo(() => {
    const o = {};
    (meta.text || []).forEach((f) => { o[f] = (item && item[f]) || ''; });
    (meta.num || []).forEach((f) => { o[f] = item && item[f] != null ? item[f] : ''; });
    (meta.bool || []).forEach((f) => { o[f] = item ? !!item[f] : f === 'is_active'; });
    Object.keys(meta.fk || {}).forEach((f) => { o[f] = (item && item[f]) || ''; });
    return o;
    // eslint-disable-next-line
  }, [item, resource]);
  const [f, setF] = useState(initial);
  useEffect(() => setF(initial), [initial]);
  const set = (k, v) => setF((p) => ({ ...p, [k]: v }));

  const save = async () => {
    const body = {};
    Object.entries(f).forEach(([k, v]) => {
      if ((meta.bool || []).includes(k)) body[k] = !!v;
      else if ((meta.num || []).includes(k)) body[k] = v === '' ? null : Number(v);
      else if (Object.keys(meta.fk || {}).includes(k)) body[k] = v ? Number(v) : null;
      else body[k] = v === '' ? null : String(v).trim();
    });
    // оптимистичная блокировка: сервер сверит version и вернёт 409,
    // если запись параллельно изменил другой пользователь
    if (item && item.version != null) body.version = item.version;
    try {
      if (item) await patch(`/api/refs/${resource}/${item.id}`, { data: body });
      else await post(`/api/refs/${resource}`, { data: body });
      toast(item ? 'Запись обновлена' : 'Запись создана', 'ok');
      onSaved();
    } catch (e) { toast(errText(e), 'err', 9000); }
  };

  return (
    <Modal open={open} onClose={onClose} title={item ? `Правка: ${item.name || item.full_name || item.plate_number || item.id}` : 'Новая запись'}
      footer={(
        <>
          <Btn kind="ghost" onClick={onClose}>Отмена</Btn>
          <Btn kind="primary" onClick={save}>Сохранить</Btn>
        </>
      )}>
      <div className="grid cols-2">
        {(meta.text || []).map((k) => (
          <Field key={k} label={LABELS[k] || k}>
            <Input value={f[k] || ''} onChange={(e) => set(k, e.target.value)} />
          </Field>
        ))}
        {Object.entries(meta.fk || {}).map(([k, r]) => (
          <Field key={k} label={LABELS[k] || k}>
            <Select value={f[k] || ''} placeholder="—" onChange={(e) => set(k, e.target.value)}>
              {fkOptions(r).map((o) => (
                <option key={o.id} value={o.id}>{o.name || o.plate_number || o.title || `#${o.id}`}</option>
              ))}
            </Select>
          </Field>
        ))}
        {(meta.num || []).map((k) => (
          <Field key={k} label={LABELS[k] || k}>
            <Num value={f[k]} onChange={(e) => set(k, e.target.value)} />
          </Field>
        ))}
      </div>
      {(meta.bool || []).map((k) => (
        <Check key={k} label={LABELS[k] || k} checked={!!f[k]} onChange={(e) => set(k, e.target.checked)} />
      ))}
      {resource === 'workers' && !item && (
        <Notice kind="info">
          Сотрудника можно добавить и прямо из подбора бригады в перекличке — должности, специальности
          и организации создадутся автоматически.
        </Notice>
      )}
    </Modal>
  );
}
