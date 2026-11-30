import React, { useState } from 'react';
import { Badge, Field, Input, Select } from './ui';

export function CatalogSelect({ entries = [], albumId, scopeId, value, onChange, currentLabel }) {
  const [query, setQuery] = useState('');
  const matches = entries.filter((item) => String(item.id) === String(value)
    || [item.name, item.code].some((text) => String(text || '').toLocaleLowerCase().includes(query.trim().toLocaleLowerCase())));
  const inAlbum = (item) => item.album_ids.includes(Number(albumId));
  const inScope = (item) => !!scopeId && item.scopes?.some((scope) => scope.construction_id === Number(scopeId));
  const group = (title, items) => items.length ? (
    <optgroup label={title}>{items.map((item) => (
      <option key={item.id} value={item.id}>{item.name}{item.code ? ` · ${item.code}` : ''}
        {item.unit ? ` · ${item.unit}` : ''}</option>
    ))}</optgroup>
  ) : null;
  return <>
    <Field label="Поиск по названию или коду">
      <Input value={query} onChange={(e) => setQuery(e.target.value)} />
    </Field>
    <Select aria-label="Позиция из базы" value={value} onChange={onChange} placeholder="Выберите…">
      {value && !matches.some((item) => String(item.id) === String(value))
        && <option value={value}>{currentLabel || 'Текущая позиция'}</option>}
      {group('Для выбранной конструкции или группы', matches.filter(inScope))}
      {group('В выбранном альбоме', matches.filter((item) => inAlbum(item) && !inScope(item)))}
      {group('В базе объекта', matches.filter((item) => !inScope(item) && !inAlbum(item) && item.on_site))}
      {group('Общий справочник', matches.filter((item) => !inScope(item) && !inAlbum(item) && !item.on_site))}
    </Select>
  </>;
}

export function CatalogReviewBadge({ item }) {
  const states = { pending: ['warn', 'На проверке'], approved: ['ok', 'Подтверждено'],
    rejected: ['err', 'Не добавлено в базу'] };
  const state = states[item.review_status];
  return state ? <><Badge kind={state[0]}>{state[1]}</Badge>
    {item.review_rejection && <div className="tiny muted">{item.review_rejection}</div>}</> : null;
}
