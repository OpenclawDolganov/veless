import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { dmy, errText, get } from '../api';
import { Badge, Btn, Card, DateInput, Field, Kpi, Loading, Notice, PageHeader, Table } from '../components/ui';
import { groupByForeman } from './dailyHeadcountGroups';

function ShiftCount({ report }) {
  if (!report) return <span className="muted">Нет отчёта</span>;
  return <Link to={`/reports/${report.report_id}`}>
    {report.people == null ? <Badge kind="warn">Не подана</Badge> : report.people}
  </Link>;
}

export default function DailyHeadcount() {
  const [date, setDate] = useState('');
  const [revision, setRevision] = useState(0);
  const [state, setState] = useState({ loading: true, data: null, error: null });

  useEffect(() => {
    let active = true;
    setState({ loading: true, data: null, error: null });
    get('/api/headcount/daily-dashboard', { on_date: date })
      .then((data) => { if (active) setState({ loading: false, data, error: null }); })
      .catch((error) => { if (active) setState({ loading: false, data: null, error }); });
    return () => { active = false; };
  }, [date, revision]);

  const { data, loading, error } = state;
  return <div>
    <PageHeader title="Численность за сутки"
      subtitle="Поданные данные на начало смены: ночь предыдущего дня + день выбранной даты"
      right={<>
        <Field label="Дата"><DateInput min="0001-01-02" value={date || data?.date || ''} onChange={(e) => setDate(e.target.value)} /></Field>
        <Btn kind="ghost" icon="⟳" onClick={() => setRevision((n) => n + 1)}>Обновить</Btn>
      </>} />
    {loading && <Loading />}
    {error && <Notice kind="err">{errText(error)}</Notice>}
    {data && <>
      <div className="grid cols-3" style={{ marginBottom: 12 }}>
        <Kpi label="Всего за сутки" value={data.total_people} kind="ok" sub="Сумма явок по отчётам двух смен" />
        <Kpi label={`Ночь · ${dmy(data.shifts.night.date)}`} value={data.shifts.night.people}
          sub={`Подано перекличек: ${data.shifts.night.submitted}`} />
        <Kpi label={`День · ${dmy(data.shifts.day.date)}`} value={data.shifts.day.people}
          sub={`Подано перекличек: ${data.shifts.day.submitted}`} />
      </div>
      <p className="muted small">Сотрудник, указанный в нескольких отчётах, учитывается в каждом из них, в том числе при работе в обе смены. Черновики переклички в сумму не входят; изменения после подачи учитываются сразу.</p>
      <Card title="Численность по прорабам" subtitle="Показаны прорабы, у которых создан хотя бы один отчёт за эти смены. Итого — сумма поданных перекличек.">
        <Table compact rows={groupByForeman(data.reports)} rowKey="foreman_id" empty="Отчётов за эти смены пока нет" columns={[
          { key: 'foreman', title: 'Прораб' },
          { key: 'code', title: 'Шифр' },
          { key: 'night', title: `Ночь · ${dmy(data.shifts.night.date)}`, num: true, render: (r) => <ShiftCount report={r.night} /> },
          { key: 'day', title: `День · ${dmy(data.shifts.day.date)}`, num: true, render: (r) => <ShiftCount report={r.day} /> },
          { key: 'total', title: 'Итого подано', num: true, render: (r) => r.total ?? '—' },
        ]} />
      </Card>
    </>}
  </div>;
}
