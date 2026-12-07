import React, { useEffect, useState } from 'react';
import { errText, get, post } from '../api';

const ACTION = { create: 'Добавить', update: 'Обновить', skip: 'Оставить', remove: 'Снять старый план' };
const TAB = { constructions: 'Конструкции', materials: 'Материалы', works: 'Работы' };
const EXCLUDED = {
  uncertain: 'неопределённые позиции', assembly_detail: 'детали, уже учтённые в каркасах',
  missing_amount: 'нет количества', missing_material: 'не определён материал',
};

export default function RdAlbumApply({ album, revision, workTypes, onApplied }) {
  const [options, setOptions] = useState({ concrete_work_id: '', rebar_work_id: '', replace_existing: false });
  const [preview, setPreview] = useState(null);
  const [tab, setTab] = useState('materials');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const endpoint = `/api/work-places/albums/${album.id}/rd-import`;

  useEffect(() => {
    let active = true;
    get(endpoint).then(({ publication }) => {
      if (active && publication) {
        const { concrete_work_id, rebar_work_id } = publication.options;
        setOptions({ concrete_work_id: concrete_work_id || '', rebar_work_id: rebar_work_id || '',
          replace_existing: false });
      }
    }).catch(() => {});
    return () => { active = false; };
  }, [endpoint]);

  function change(key, value) {
    setOptions((current) => ({ ...current, [key]: value }));
    setPreview(null);
  }

  async function run(apply) {
    setBusy(true); setError('');
    const values = { ...options, concrete_work_id: options.concrete_work_id || null, rebar_work_id: options.rebar_work_id || null };
    try {
      const path = `${endpoint}/${revision.id}`;
      if (apply) {
        const result = await post(`${path}/apply`, { ...values, token: preview.token });
        onApplied?.(result);
      } else {
        const result = await post(`${path}/preview`, values);
        setPreview(result);
      }
    } catch (e) {
      setError(errText(e));
      setPreview(null);
    } finally { setBusy(false); }
  }

  const rowText = (value, unit) => value == null ? '—' : `${Number(value).toLocaleString('ru-RU', { maximumFractionDigits: 3 })} ${unit || ''}`;
  const rows = preview?.rows.filter((row) => row.kind === tab) || [];
  const rebar = (preview?.rows || []).filter((row) => row.kind === 'materials' && row.steel);
  const rebarWrites = rebar.filter((row) => row.action === 'create' || row.action === 'update').length;
  return <section className="rd-panel rd-album" aria-label="Заполнение вкладок альбома">
    <header className="rd-panel-header">
      <div><strong>Сохранение в альбом {album.code}</strong>
        <small>Конструкции и материалы попадут в общие справочники и план этого альбома.</small></div>
    </header>
    <div className="rd-album-body">
      <p>Арматура переносится во вкладку «Материалы» и в свод арматуры. Вид работы нужен только для заполнения вкладки «Работы».</p>
      <div className="rd-fields">
        {[['concrete', 'Бетон'], ['rebar', 'Арматура']].map(([kind, title]) =>
          <label key={kind}>{title}: вид работы
            <select value={options[`${kind}_work_id`]} disabled={busy} onChange={(e) => change(`${kind}_work_id`, e.target.value)}>
              <option value="">Не добавлять работу</option>
              {workTypes.filter((work) => work[`is_${kind}`] && !work.is_shop).map((work) =>
                <option key={work.id} value={work.id}>{work.name}</option>)}
            </select>
          </label>)}
      </div>
      <div className="rd-actions rd-album-actions">
        <label><input type="checkbox" checked={options.replace_existing} disabled={busy}
          onChange={(e) => change('replace_existing', e.target.checked)} /> Обновить существующие планы при совпадении позиций</label>
        <button type="button" disabled={busy} onClick={() => run(false)}>Проверить перенос</button>
      </div>
      {error && <p className="rd-alert" role="alert">{error}</p>}
      {preview?.already_applied && <p role="status">Эта ревизия уже сохранена в альбоме с такими настройками.</p>}
      {preview && !preview.already_applied && <>
        {!!rebar.length && <p role="status">Арматура: к добавлению или обновлению — {rebarWrites},
          без изменений — {rebar.length - rebarWrites}. Причины указаны во вкладке «Материалы» предпросмотра.</p>}
        <p>Добавить: {preview.counts.create || 0} · Обновить: {preview.counts.update || 0} · Оставить: {preview.counts.skip || 0}
          {preview.counts.remove > 0 && ` · Снять прежний план: ${preview.counts.remove}`}</p>
        {!!Object.keys(preview.excluded).length && <p className="muted">В план не войдут: {Object.entries(preview.excluded)
          .map(([key, n]) => `${EXCLUDED[key] || key} — ${n}`).join('; ')}.</p>}
        {!!preview.issues.length && <ul className="rd-alert">{preview.issues.map((issue, i) => <li key={i}>{issue}</li>)}</ul>}
        <div className="rd-actions">
          {Object.entries(TAB).map(([key, title]) => <button key={key} className={tab === key ? 'rd-primary' : ''}
            type="button" onClick={() => setTab(key)} aria-pressed={tab === key}>{title} ({preview.rows.filter((r) => r.kind === key).length})</button>)}
        </div>
        {!!rows.length && <div className="rd-table-scroll"><table className="rd-table">
          <thead><tr><th>Позиция</th><th>Конструкция</th><th>Было</th><th>По РД</th><th>Действие</th></tr></thead>
          <tbody>{rows.map((r, i) => <tr key={i}>
            <td>{r.name}</td><td>{r.scope || 'Без привязки'}</td>
            <td>{tab === 'constructions' ? r.before || '—' : rowText(r.before?.quantity, r.unit)}</td>
            <td>{rowText(r.quantity, r.unit)}</td>
            <td>{ACTION[r.action]}{r.reason && <small>{r.reason}</small>}</td>
          </tr>)}</tbody>
        </table></div>}
        <div className="rd-actions rd-album-actions">
          <button type="button" className="rd-primary" disabled={busy || !preview.can_apply}
            onClick={() => run(true)}>Подтвердить сохранение в альбом</button>
        </div>
      </>}
    </div>
  </section>;
}
