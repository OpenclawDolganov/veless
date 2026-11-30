import React, { useState } from 'react';
import { download, errText, nf, upload } from '../api';
import { Btn, Check, Field, Input, Modal, Notice, Table } from './ui';

const ACTION = { create: 'Добавить', update: 'Обновить', skip: 'Пропустить' };

export default function AlbumImport({ album, onClose, onApplied }) {
  const path = `/api/work-places/albums/${album.id}/import`;
  const [file, setFile] = useState(null);
  const [update, setUpdate] = useState(false);
  const [preview, setPreview] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const run = async (action) => {
    setBusy(true);
    setError('');
    try { await action(); }
    catch (e) { setError(errText(e)); if (e.status === 409) setPreview(null); }
    finally { setBusy(false); }
  };

  return <Modal open wide onClose={busy ? () => {} : onClose} title={`Импорт Excel · ${album.code}`}
    footer={<>
      <Btn onClick={onClose} disabled={busy}>Отмена</Btn>
      <Btn disabled={!file || busy} onClick={() => run(async () => {
        setPreview(null);
        setPreview(await upload(path + '/preview', file, { update }));
      })}>Предпросмотр</Btn>
      <Btn kind="primary" busy={busy} disabled={!preview?.can_apply} onClick={() => run(async () => {
        const counts = await upload(path + '/apply', file, { update, token: preview.token });
        onApplied(counts);
      })}>Применить импорт</Btn>
    </>}>
    <p>Загрузите плановые объёмы с листа «Работы», «Материалы» или обоих листов. Новые позиции
      справочника, отмеченные в предпросмотре, будут доступны в отчётах объекта после применения.
      По обозначению можно найти существующую конструкцию. Для новой укажите наименование.
      Группы для материалов создаются во вкладке «Конструкции».</p>
    <Btn disabled={busy} onClick={() => run(() => download(path + '/template', {}, 'Импорт альбома.xlsx'))}>
      Скачать шаблон
    </Btn>
    <Field label="Книга Excel (.xlsx)">
      <Input type="file" accept=".xlsx" disabled={busy}
        onChange={(e) => { setFile(e.target.files[0]); setPreview(null); setError(''); }} />
    </Field>
    <Check label="Обновлять уже внесённые плановые объёмы" checked={update} disabled={busy}
      onChange={(e) => { setUpdate(e.target.checked); setPreview(null); }} />
    {error && <Notice kind="err">{error}</Notice>}
    {preview && <>
      <p>Добавить: {preview.counts.create} · Обновить: {preview.counts.update} ·
        Пропустить: {preview.counts.skip} · Новых в справочнике: {preview.counts.new_refs} · Новых конструкций: {preview.counts.new_constructions}</p>
      {preview.row_count > preview.rows.length && <p>Показано первых {preview.rows.length} строк из {preview.row_count}.</p>}
      {preview.issue_count > preview.issues.length && <p>Показано первых {preview.issues.length} ошибок из {preview.issue_count}.</p>}
      {!!preview.issues.length && <Notice kind="err" title="Исправьте строки файла">
        <ul>{preview.issues.map((issue) => (
          <li key={`${issue.sheet}:${issue.row}`}>{issue.sheet && `${issue.sheet}, строка ${issue.row}: `}{issue.error}</li>
        ))}</ul>
      </Notice>}
      <Table compact rows={preview.rows.map((row) => ({ ...row, id: row.sheet + ":" + row.row }))} columns={[
        { key: 'sheet', title: 'Лист' }, { key: 'row', title: 'Строка' },
        { key: 'name', title: 'Позиция', render: (r) => <>{r.name}{!r.ref_id && ' · новая в справочнике'}</> },
        { key: 'construction_name', title: 'Наименование конструкции' }, { key: 'designation', title: 'Обозначение' },
        { key: 'unit', title: 'Ед.' },
        { key: 'before', title: 'Текущий план', render: (r) => r.before == null ? '—' : nf(r.before, 3) },
        { key: 'quantity', title: 'План из файла', render: (r) => nf(r.quantity, 3) },
        { key: 'action', title: 'Действие', render: (r) => ACTION[r.action] },
      ]} />
    </>}
  </Modal>;
}
