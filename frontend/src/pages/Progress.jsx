/* Прогресс объекта: план/факт по видам работ, альбомы РД (арматура + бетон),
 * цех, сменные задания (планы) — их ставит инженер ПТО. */
import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { del, get, nf, patch, post, shiftIso, todayIso, errText, dmy } from '../api';
import { useApp, useLoad, useToast } from '../store';
import { useRefs } from '../data';
import {
  Badge, Bar, Btn, Card, DateInput, Field, Input, Kpi, Loading, Modal, Notice, Num,
  PageHeader, Select, Table,
} from '../components/ui';

export default function Progress() {
  const app = useApp();
  const { toast } = useToast();
  const { refs } = useRefs();
  const [from, setFrom] = useState(shiftIso(-30));
  const [to, setTo] = useState(todayIso());
  const [foremen, setForemen] = useState([]);
  const [planForm, setPlanForm] = useState(null);

  const prog = useLoad(() => get('/api/dashboard/progress', { date_from: from, date_to: to }), [from, to]);
  const plans = useLoad(() => get('/api/plans', { date_from: from, date_to: to }), [from, to]);

  useEffect(() => {
    get('/api/reports-center/list').then((d) => setForemen((d.filters_meta && d.filters_meta.foremen) || []))
      .catch(() => {});
  }, []);

  const removePlan = async (id) => {
    if (!window.confirm('Удалить сменное задание?')) return;
    try { await del(`/api/plans/${id}`); toast('План удалён', 'ok'); plans.reload(); }
    catch (e) { toast(errText(e), 'err', 8000); }
  };

  if (prog.loading) return <Loading />;
  if (prog.error) return <Notice kind="err">{errText(prog.error)}</Notice>;
  const p = prog.data || {};
  const rb = p.rebar || {};
  const sh = p.shop || {};

  return (
    <div>
      <PageHeader title="Прогресс объекта" subtitle={p.period ? `Период ${p.period.from} … ${p.period.to}` : ''}
        right={(
          <>
            <DateInput value={from} onChange={(e) => setFrom(e.target.value)} />
            <DateInput value={to} onChange={(e) => setTo(e.target.value)} />
            <Btn kind="ghost" icon="⟳" onClick={() => { prog.reload(); plans.reload(); }}>Обновить</Btn>
            <Link className="btn" to="/reports-center">Центр отчётов</Link>
            {app.can.editRefs && <Btn kind="primary" icon="+" onClick={() => setPlanForm({})}>Сменное задание</Btn>}
          </>
        )} />

      <div className="grid cols-6" style={{ marginBottom: 12 }}>
        <Kpi label="Арматура: объём работ по РД" value={`${nf(rb.planned, 1)} кг`} />
        <Kpi label="Изготовлено" value={`${nf(rb.manufactured, 1)} кг`} kind="info"
          sub={`${nf(rb.manufacture_readiness, 2)} % объёма по РД`} />
        <Kpi label="Смонтировано" value={`${nf(rb.installed, 1)} кг`} kind="ok"
          sub={`${nf(rb.readiness, 2)} % изготовления`} />
        <Kpi label="Остаток на складе" value={`${nf(rb.remaining, 1)} кг`} kind="warn" />
        <Kpi label="Цех" value={`${nf(sh.weight, 1)} кг`} sub={`${sh.records} записей · за период ${nf(sh.period_weight, 1)} кг`} />
        <Kpi label="Планов в периоде" value={(plans.data && plans.data.items || []).length}
          sub={`закрыто: ${(plans.data && plans.data.items || []).filter((x) => x.status === 'done').length}`} />
      </div>

      <Card title="План / факт по видам работ"
        subtitle="План — из сменных заданий, факт — из журнала выполнения">
        <Table compact rows={p.by_work_type || []} empty="За период фактов нет" columns={[
          { key: 'work_type', title: 'Вид работ' },
          { key: 'plan', title: 'План', num: true, render: (r) => nf(r.plan, 2) },
          { key: 'fact', title: 'Факт', num: true, render: (r) => nf(r.fact, 2) },
          { key: 'facts', title: 'Записей', num: true },
          { key: 'deviation', title: 'Отклонение', num: true, render: (r) => (
            <span style={{ color: r.deviation < 0 ? 'var(--err)' : 'var(--ok)' }}>{nf(r.deviation, 2)}</span>
          ) },
          { key: 'percent', title: '%', num: true, render: (r) => (r.percent === null ? <Badge>без плана</Badge> : (
            <div style={{ minWidth: 86 }}>
              <div>{nf(r.percent, 1)} %</div><Bar value={r.percent} kind={r.percent >= 100 ? 'ok' : 'warn'} />
            </div>
          )) },
        ]} />
      </Card>

      <Card title="Альбомы РД: армирование и бетон">
        <Table compact rows={p.albums || []} empty="Нет данных" columns={[
          { key: 'album', title: 'Альбом' },
          { key: 'name', title: 'Название' },
          { key: 'section', title: 'Секция' },
          { key: 'rebar_planned', title: 'Арматура: объём работ по РД (кг)', num: true, render: (r) => nf(r.rebar_planned, 1) },
          { key: 'rebar_manufactured', title: 'изготовлено', num: true, render: (r) => nf(r.rebar_manufactured, 1) },
          { key: 'rebar_installed', title: 'смонтировано', num: true, render: (r) => nf(r.installed !== undefined ? r.installed : r.rebar_installed, 1) },
          { key: 'rebar_percent', title: '%', num: true, render: (r) => nf(r.rebar_percent, 1) },
          { key: 'concrete_volume', title: 'Бетон: объём работ по РД (м³)', num: true, render: (r) => nf(r.concrete_volume, 1) },
          { key: 'concrete_poured', title: 'уложено, м³', num: true, render: (r) => nf(r.concrete_poured, 1) },
          { key: 'concrete_percent', title: '%', num: true, render: (r) => (
            <div style={{ minWidth: 86 }}>
              <div>{nf(r.concrete_percent, 1)} %</div><Bar value={r.concrete_percent} kind={r.concrete_percent >= 100 ? 'ok' : 'warn'} />
            </div>
          ) },
        ]} />
      </Card>

      <Card title="Сменные задания (планы)"
        subtitle="Прораб видит их на экране «Работы на сегодня» и закрывает фактами"
        right={app.can.editRefs && <Btn sm kind="primary" icon="+" onClick={() => setPlanForm({})}>Добавить</Btn>}>
        <Table compact rows={(plans.data && plans.data.items) || []} empty="Планов на период нет" columns={[
          { key: 'plan_date', title: 'Дата', render: (r) => dmy(r.plan_date) },
          { key: 'work_type', title: 'Вид работ' },
          { key: 'foreman', title: 'Прораб', render: (r) => r.foreman || '—' },
          { key: 'section', title: 'Секция', render: (r) => r.section || '—' },
          { key: 'album', title: 'Альбом', render: (r) => r.album || '—' },
          { key: 'planned_volume', title: 'План', num: true, render: (r) => `${nf(r.planned_volume, 2)} ${r.unit || ''}` },
          { key: 'fact_volume', title: 'Факт', num: true, render: (r) => nf(r.fact_volume, 2) },
          { key: 'status', title: 'Статус', render: (r) => <Badge kind={r.status === 'done' ? 'ok' : 'warn'}>{r.status}</Badge> },
          { key: 'note', title: 'Примечание', cls: 'detailed', render: (r) => r.note || '—' },
          app.can.editRefs && { key: 'act', title: '', render: (r) => (
            <span className="btn-row">
              <Btn sm onClick={() => setPlanForm({ item: r })}>✎</Btn>
              {r.status !== 'done' && (
                <Btn sm kind="ghost" onClick={async () => {
                  try { await patch(`/api/plans/${r.id}`, { data: { status: 'done' } }); toast('План закрыт', 'ok'); plans.reload(); }
                  catch (e) { toast(errText(e), 'err', 8000); }
                }}>✓</Btn>
              )}
              <Btn sm kind="ghost" onClick={() => removePlan(r.id)}>✕</Btn>
            </span>
          ) },
        ].filter(Boolean)} />
      </Card>

      {planForm && refs && (
        <PlanForm open item={planForm.item} refs={refs} foremen={foremen} defaultDate={to}
          onClose={() => setPlanForm(null)}
          onSaved={() => { setPlanForm(null); plans.reload(); prog.reload(); }} />
      )}
    </div>
  );
}

function PlanForm({ open, onClose, onSaved, item, refs, foremen, defaultDate }) {
  const { toast } = useToast();
  const [f, setF] = useState({
    work_type_id: (item && item.work_type_id) || '', plan_date: (item && item.plan_date) || defaultDate,
    foreman_id: (item && item.foreman_id) || '', planned_volume: (item && item.planned_volume) ?? '',
    section_id: (item && item.section_id) || '', album_id: (item && item.album_id) || '',
    status: (item && item.status) || 'planned', note: (item && item.note) || '',
  });
  const set = (k, v) => setF((p) => ({ ...p, [k]: v }));
  const save = async () => {
    const body = {
      work_type_id: Number(f.work_type_id), plan_date: f.plan_date,
      foreman_id: f.foreman_id ? Number(f.foreman_id) : null,
      planned_volume: Number(f.planned_volume || 0),
      section_id: f.section_id ? Number(f.section_id) : null,
      album_id: f.album_id ? Number(f.album_id) : null,
      status: f.status, note: f.note.trim() || null,
    };
    try {
      if (item) await patch(`/api/plans/${item.id}`, { data: body });
      else await post('/api/plans', { data: body });
      toast(item ? 'План обновлён' : 'Сменное задание создано', 'ok');
      onSaved();
    } catch (e) { toast(errText(e), 'err', 8000); }
  };
  return (
    <Modal open={open} onClose={onClose} narrow title={item ? 'Правка сменного задания' : 'Сменное задание'}
      footer={(
        <>
          <Btn kind="ghost" onClick={onClose}>Отмена</Btn>
          <Btn kind="primary" disabled={!f.work_type_id} onClick={save}>Сохранить</Btn>
        </>
      )}>
      <Field label="Вид работ *">
        <Select value={f.work_type_id} placeholder="Выберите…" onChange={(e) => set('work_type_id', e.target.value)}>
          {refs.workTypes.filter((w) => w.is_active !== false && !w.is_shop).map((w) => (
            <option key={w.id} value={w.id}>{w.name}{w.unit ? ` · ${w.unit}` : ''}</option>
          ))}
        </Select>
      </Field>
      <div className="grid cols-2">
        <Field label="Дата"><DateInput value={f.plan_date} onChange={(e) => set('plan_date', e.target.value)} /></Field>
        <Field label="Прораб">
          <Select value={f.foreman_id} placeholder="—" onChange={(e) => set('foreman_id', e.target.value)}>
            {foremen.map((x) => <option key={x.id} value={x.id}>{x.name} ({x.code || '—'})</option>)}
          </Select>
        </Field>
        <Field label="Плановый объём"><Num value={f.planned_volume} min="0" onChange={(e) => set('planned_volume', e.target.value)} /></Field>
        <Field label="Статус">
          <Select value={f.status} onChange={(e) => set('status', e.target.value)}
            options={[{ id: 'planned', title: 'Запланировано' }, { id: 'in_progress', title: 'В работе' },
              { id: 'done', title: 'Выполнено' }, { id: 'cancelled', title: 'Отменено' }]} />
        </Field>
        <Field label="Секция">
          <Select value={f.section_id} placeholder="—" onChange={(e) => set('section_id', e.target.value)}>
            {refs.sections.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </Select>
        </Field>
        <Field label="Альбом РД">
          <Select value={f.album_id} placeholder="—" onChange={(e) => set('album_id', e.target.value)}>
            {refs.albums.map((a) => <option key={a.id} value={a.id}>{a.code} · {a.name}</option>)}
          </Select>
        </Field>
      </div>
      <Field label="Примечание"><Input value={f.note} onChange={(e) => set('note', e.target.value)} /></Field>
    </Modal>
  );
}
