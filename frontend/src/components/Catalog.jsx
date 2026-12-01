import React, { useState } from 'react';
import { useCatalogText } from '../catalogTranslations';
import { useI18n } from '../i18n';
import { Badge, Field, Input, Select } from './ui';

export function CatalogSelect({ entries = [], albumId, scopeId, value, onChange, currentLabel, translationKind }) {
  const { t } = useI18n();
  const localize = useCatalogText();
  const nameOf = (item) => translationKind ? localize(translationKind, item.id, item.name) : item.name;
  const unitOf = (item) => localize('unit', item.unit_id, item.unit);
  const [query, setQuery] = useState('');
  const matches = entries.filter((item) => String(item.id) === String(value)
    || [item.name, nameOf(item), item.code].some((text) => String(text || '').toLocaleLowerCase().includes(query.trim().toLocaleLowerCase())));
  const inAlbum = (item) => item.album_ids.includes(Number(albumId));
  const inScope = (item) => !!scopeId && item.scopes?.some((scope) => scope.construction_id === Number(scopeId));
  const group = (title, items) => items.length ? (
    <optgroup label={title}>{items.map((item) => (
      <option key={item.id} value={item.id}>{nameOf(item)}{item.code ? ` · ${item.code}` : ''}
        {item.unit ? ` · ${unitOf(item)}` : ''}</option>
    ))}</optgroup>
  ) : null;
  return <>
    <Field label={t('catalog.search')}>
      <Input value={query} onChange={(e) => setQuery(e.target.value)} />
    </Field>
    <Select aria-label={t('catalog.choice')} value={value} onChange={onChange} placeholder={t('common.select')}>
      {value && !matches.some((item) => String(item.id) === String(value))
        && <option value={value}>{currentLabel || t('catalog.current')}</option>}
      {group(t('catalog.scope'), matches.filter(inScope))}
      {group(t('catalog.album'), matches.filter((item) => inAlbum(item) && !inScope(item)))}
      {group(t('catalog.site'), matches.filter((item) => !inScope(item) && !inAlbum(item) && item.on_site))}
      {group(t('catalog.common'), matches.filter((item) => !inScope(item) && !inAlbum(item) && !item.on_site))}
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
