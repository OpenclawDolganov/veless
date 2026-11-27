/* «Этап 2»: что уже реализовано и что планируется следующими очередями. */
import React from 'react';
import { get, errText } from '../api';
import { useLoad } from '../store';
import { Badge, Card, Kpi, Loading, Notice, PageHeader } from '../components/ui';

export default function Phase2() {
  const { data, loading, error } = useLoad(() => get('/api/phase2'), []);
  if (loading) return <Loading />;
  if (error) return <Notice kind="err">{errText(error)}</Notice>;
  if (!data) return null;

  return (
    <div>
      <PageHeader title="Этап 2" subtitle="Состав работ второй очереди: что готово и что в планах" />

      <div className="grid cols-3" style={{ marginBottom: 12 }}>
        <Kpi label="Реализовано блоков" value={data.counts.done} kind="ok" />
        <Kpi label="В планах" value={data.counts.planned} kind="warn" />
        <Kpi label="Фотофиксация" value="исключена" sub="решение заказчика: веб-интерфейс без фото" />
      </div>

      <Card title="Реализовано">
        <div className="stack">
          {data.done.map((d) => (
            <div className="queue-item" key={d.key}>
              <Badge kind="ok">готово</Badge>
              <div style={{ flex: 1 }}>
                <div className="small" style={{ fontWeight: 650 }}>{d.title}</div>
              </div>
            </div>
          ))}
        </div>
      </Card>

      <Card title="Запланировано следующими очередями">
        <div className="stack">
          {data.planned.map((d) => (
            <div className="queue-item" key={d.key} style={{ alignItems: 'flex-start' }}>
              <Badge kind="warn">план</Badge>
              <div style={{ flex: 1 }}>
                <div className="small" style={{ fontWeight: 650 }}>{d.title}</div>
                <div className="tiny muted">{d.desc}</div>
              </div>
            </div>
          ))}
        </div>
      </Card>

      <Card title="Ограничения по требованию заказчика" flat>
        <ul className="small" style={{ margin: 0, paddingLeft: 18 }}>
          <li>Фотофиксация исключена из веб-приложения, API и отчётов (таблица <code>photos_archive</code> сохранена как архив).</li>
          <li>Финансовый учёт, бюджеты и себестоимость не ведутся.</li>
          <li>Интеграции с 1С, BIM, IoT, геолокацией, QR, голосовым вводом и нативные приложения — вне объёма.</li>
          <li>Подпись отчёта — простая электронная: ФИО, роль, момент времени и запись в журнале аудита (без криптографии).</li>
          <li>Роли «Заказчик» нет; офис не редактирует чужие факты и отчёты — только просматривает и возвращает.</li>
          <li>Используемые записи справочников не удаляются, а деактивируются (409 с сообщением).</li>
        </ul>
      </Card>
    </div>
  );
}
