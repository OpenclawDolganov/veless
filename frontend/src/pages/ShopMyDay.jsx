/* «Цех: мой день» — ежедневный ввод мастера арматурного цеха.
 * Записи журнала автоматически создают работу «Изготовление арматурных деталей»
 * в ежедневном отчёте; после отправки отчёта день заморожен. */
import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { del, download, get, nf, post, patch, todayIso, errText } from '../api';
import { useApp, useLoad, useToast } from '../store';
import { uid } from '../offline/queue';
import {
  Badge, Btn, Card, DateInput, Field, Input, Kpi, Loading, Modal, Notice, Num,
  PageHeader, Select, Table,
} from '../components/ui';

export default function ShopMyDay() {
  const app = useApp();
  const { toast } = useToast();
  const [date, setDate] = useState(todayIso());
  const [form, setForm] = useState(null);
  const { can } = useApp();
  const { data, loading, error, reload } = useLoad(() => get('/api/rebar/shop/my-day', { on_date: date }), [date]);

  const remove = async (id) => {
    if (!window.confirm('Удалить запись? Изготовленный вес будет пересчитан.')) return;
    try { await del(`/api/rebar/shop/records/${id}`); toast('Запись удалена', 'ok'); reload(); }
    catch (e) { toast(errText(e), 'err', 8000); }
  };

  if (loading) return <Loading />;
  if (error) return <Notice kind="err">{errText(error)}</Notice>;
  if (!data) return null;

  return (
    <div>
      <PageHeader title="Цех: мой день" subtitle={`Выпуск арматурных изделий · ${data.date}`}
        right={(
          <>
            <DateInput value={date} max={todayIso()} onChange={(e) => setDate(e.target.value)} />
            <Btn kind="ghost" icon="⟳" onClick={reload}>Обновить</Btn>
            <Btn kind="ghost" icon="⬇" onClick={() => download('/api/rebar/shop/progress.xlsx', {}, 'progress-ceh.xlsx')
              .then((n) => toast(`Сохранено: ${n}`, 'ok')).catch((e) => toast(errText(e), 'err'))}>
              Прогресс цеха (XLSX)
            </Btn>
            {(can.admin || can.foreman) && !data.frozen && <Btn kind="primary" icon="+" onClick={() => setForm({})}>Запись изготовления</Btn>}
            <Link className="btn" to="/daily-report">Ежедневный отчёт</Link>
          </>
        )} />

      <Notice kind={data.frozen ? 'err' : 'info'}>{data.banner}</Notice>

      <div className="grid cols-4" style={{ marginBottom: 12 }}>
        <Kpi label="Изготовлено за день" value={`${nf(data.totals.weight, 1)} кг`} kind="ok" />
        <Kpi label="Записей" value={data.totals.records} />
        <Kpi label="Авто-факт в отчёте" value={data.auto_fact ? `${nf(data.auto_fact.volume, 1)} кг` : 'не создан'}
          sub={data.auto_fact ? `#${data.auto_fact.id} · ${data.auto_fact.work_type}` : data.work_type}
          kind={data.auto_fact ? 'ok' : 'warn'} />
        <Kpi label="Отчёт за день" value={data.frozen ? 'отправлен (заморожен)' : 'черновик'}
          kind={data.frozen ? 'err' : 'warn'}
          sub={data.frozen_report_id ? `#${data.frozen_report_id}` : '—'} />
      </div>

      <Card title={`Записи журнала за ${data.date}`}
        right={(can.admin || can.foreman) && !data.frozen && <Btn sm kind="primary" icon="+" onClick={() => setForm({})}>Добавить</Btn>}>
        <Table compact rows={data.records} empty="Записей за этот день нет" columns={[
          { key: 'album_code', title: 'Альбом' },
          { key: 'construct', title: 'Конструкция' },
          { key: 'element', title: 'Элемент' },
          { key: 'position_no', title: 'Поз.' },
          { key: 'diameter', title: 'Ø', num: true, render: (r) => nf(r.diameter, 0) },
          { key: 'grade', title: 'Класс' },
          { key: 'count', title: 'Шт', num: true, render: (r) => nf(r.count, 0) },
          { key: 'length', title: 'Длина, м', num: true, render: (r) => nf(r.length, 2) },
          { key: 'weight_per_meter', title: 'кг/м', num: true, render: (r) => nf(r.weight_per_meter, 3) },
          { key: 'weight', title: 'Вес, кг', num: true, render: (r) => <b>{nf(r.weight, 1)}</b> },
          { key: 'brigade', title: 'Бригада', render: (r) => r.brigade || '—' },
          { key: 'shift', title: 'Смена', render: (r) => r.shift || '—' },
          { key: 'linked', title: 'Свод', render: (r) => (r.linked ? <Badge kind="ok">привязана</Badge> : <Badge kind="warn">нет</Badge>) },
          (can.admin || can.foreman) && !data.frozen && { key: 'act', title: '', render: (r) => (
            <span className="btn-row">
              <Btn sm onClick={() => setForm({ item: r })}>✎</Btn>
              <Btn sm kind="ghost" onClick={() => remove(r.id)}>✕</Btn>
            </span>
          ) },
        ].filter(Boolean)}
          total={{ album_code: 'Итого', weight: nf(data.totals.weight, 1) }} />
        <div className="tiny muted" style={{ marginTop: 8 }}>
          Работу «{data.work_type}» править вручную нельзя: она создаётся из журнала и попадает
          в форму «Отчёт за смену» автоматически. Офис видит журнал во вкладке «Арматура → Цех».
        </div>
      </Card>

      {form && (
        <RecordForm open item={form.item} date={date} onClose={() => setForm(null)}
          onSaved={() => { setForm(null); reload(); }} />
      )}
    </div>
  );
}

function RecordForm({ open, onClose, onSaved, item, date }) {
  const { toast } = useToast();
  const [q, setQ] = useState('');
  const [found, setFound] = useState([]);
  const [f, setF] = useState({
    position_id: (item && item.position_id) || '', record_date: (item && item.record_date) || date,
    count: (item && item.count) || '', length: item ? (item.length ?? '') : '',
    weight_per_meter: item ? (item.weight_per_meter ?? '') : '', brigade: (item && item.brigade) || '',
    shift: (item && item.shift) || 'day', note: (item && item.note) || '',
  });
  const set = (k, v) => setF((p) => ({ ...p, [k]: v }));

  useEffect(() => {
    if (q.trim().length < 2) { setFound([]); return undefined; }
    const id = setTimeout(() => {
      get('/api/rebar/shop/positions-search', { q: q.trim(), limit: 15 })
        .then((d) => setFound(d.items || [])).catch(() => setFound([]));
    }, 280);
    return () => clearTimeout(id);
  }, [q]);

  const weight = Number(f.count || 0) * Number(f.length || 0) * Number(f.weight_per_meter || 0);

  const save = async () => {
    const body = {
      record_date: f.record_date, position_id: Number(f.position_id), count: Number(f.count || 0),
      length: f.length === '' ? null : Number(f.length),
      weight_per_meter: f.weight_per_meter === '' ? null : Number(f.weight_per_meter),
      brigade: f.brigade.trim() || null, shift: f.shift || null, note: f.note.trim() || null,
    };
    try {
      if (item) await patch(`/api/rebar/shop/records/${item.id}`, body);
      else await post('/api/rebar/shop/records', { ...body, client_uid: uid() });
      toast(item ? 'Запись обновлена' : 'Запись добавлена — работа в отчёте обновлена', 'ok');
      onSaved();
    } catch (e) { toast(errText(e), 'err', 8000); }
  };

  return (
    <Modal open={open} onClose={onClose} title={item ? 'Правка записи цеха' : 'Изготовление арматурных деталей'}
      footer={(
        <>
          <Btn kind="ghost" onClick={onClose}>Отмена</Btn>
          <Btn kind="primary" disabled={!f.position_id || !Number(f.count)} onClick={save}>Сохранить</Btn>
        </>
      )}>
      <Field label="Поиск позиции свода (номер, Ø, шифр альбома)">
        <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Например: 188 или Ø14 КЖ-15.12" />
      </Field>
      {!!found.length && (
        <Table compact rows={found} columns={[
          { key: 'album_code', title: 'Альбом' },
          { key: 'position_no', title: 'Поз.' },
          { key: 'construct', title: 'Конструкция' },
          { key: 'element', title: 'Элемент' },
          { key: 'diameter', title: 'Ø', num: true },
          { key: 'grade', title: 'Класс' },
          { key: 'length', title: 'Длина', num: true },
          { key: 'weight_per_meter', title: 'кг/м', num: true },
          { key: 'act', title: '', render: (p) => (
            <Btn sm onClick={() => {
              setF((s) => ({ ...s, position_id: p.id, length: p.length, weight_per_meter: p.weight_per_meter }));
              setFound([]); setQ('');
            }}>Выбрать</Btn>
          ) },
        ]} />
      )}
      <div className="grid cols-3">
        <Field label="Позиция свода (ID) *">
          <Input value={f.position_id} onChange={(e) => set('position_id', e.target.value)} />
        </Field>
        <Field label="Дата"><DateInput value={f.record_date} onChange={(e) => set('record_date', e.target.value)} /></Field>
        <Field label="Штук *"><Num value={f.count} min="0" onChange={(e) => set('count', e.target.value)} /></Field>
        <Field label="Длина, м"><Num value={f.length} onChange={(e) => set('length', e.target.value)} /></Field>
        <Field label="кг/м"><Num value={f.weight_per_meter} onChange={(e) => set('weight_per_meter', e.target.value)} /></Field>
        <Field label="Вес (расчёт сервера)"><Input value={`${nf(weight, 1)} кг`} disabled /></Field>
        <Field label="Бригада"><Input value={f.brigade} onChange={(e) => set('brigade', e.target.value)} placeholder="Цех-1" /></Field>
        <Field label="Смена">
          <Select value={f.shift} onChange={(e) => set('shift', e.target.value)}
            options={[{ id: 'day', title: 'День' }, { id: 'night', title: 'Ночь' }]} />
        </Field>
        <Field label="Примечание"><Input value={f.note} onChange={(e) => set('note', e.target.value)} /></Field>
      </div>
    </Modal>
  );
}
