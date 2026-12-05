import React, { useEffect, useState } from 'react';
import { del, errText, get, patch } from '../api';

export default function RdAlbumComments({ albumId }) {
  const url = `/api/work-places/albums/${albumId}/rd-comments`;
  const [rows, setRows] = useState(null);
  const [error, setError] = useState('');
  const [editing, setEditing] = useState(null);
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const [showClosed, setShowClosed] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    get(url, undefined, { signal: controller.signal }).then(setRows).catch((e) => {
      if (!controller.signal.aborted) setError(errText(e));
    });
    return () => controller.abort();
  }, [url]);

  async function update(action) {
    setBusy(true);
    setError('');
    try {
      const updated = await action();
      setRows((current) => current.map((row) => row.id === updated.id ? updated : row));
      setEditing(null);
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }

  const visible = rows?.filter((row) => showClosed || !row.resolved);
  return <section aria-label="Комментарии к альбому">
    <h3>Комментарии к альбому</h3>
    <p>Ошибки, найденные при проверке опубликованных ревизий РД.</p>
    {error && <p role="alert">{error}</p>}
    {!rows && !error && <p role="status">Загрузка комментариев…</p>}
    {rows && <label>
      <input type="checkbox" checked={showClosed} onChange={(e) => {
        setShowClosed(e.target.checked);
        setEditing(null);
      }} /> Показать закрытые
    </label>}
    {visible?.length === 0 && <p>{showClosed ? 'Комментариев нет.' : 'Открытых ошибок нет.'}</p>}
    {visible?.map((row) => <article className="rd-issue" key={row.id}>
      <span className={`rd-pill rd-${row.resolved ? 'done' : 'error'}`}>{row.code}{row.resolved ? ' · Закрыто' : ''}</span>
      <div><strong>{row.message}</strong>
        <small>Ревизия {row.revision}{row.sheet_no > 0 ? ` · Лист ${row.sheet_no}` : ''}{row.pos ? ` · ${row.pos}` : ''}</small>
        {row.resolution_note && <p>{row.resolution_note}</p>}
      </div>
      <div className="rd-actions">
        <button disabled={busy} onClick={() => { setEditing(row.id); setNote(row.resolution_note || ''); }}>
          Редактировать комментарий
        </button>
        {!row.resolved && <button disabled={busy || editing === row.id}
          onClick={() => update(() => del(`${url}/${row.id}`))}>Закрыть ошибку</button>}
      </div>
      {editing === row.id && <form className="rd-resolution" onSubmit={(e) => {
        e.preventDefault();
        update(() => patch(`${url}/${row.id}`, { note }));
      }}>
        <textarea aria-label="Текст комментария" maxLength={2000} value={note}
          onChange={(e) => setNote(e.target.value)} disabled={busy} />
        <button type="submit" disabled={busy}>Сохранить</button>
        <button type="button" disabled={busy} onClick={() => setEditing(null)}>Отмена</button>
      </form>}
    </article>)}
  </section>;
}
