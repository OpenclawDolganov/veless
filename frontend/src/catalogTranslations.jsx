import React, { createContext, useContext, useEffect, useState } from 'react';
import { get } from './api';
import { useI18n } from './i18n';

const Translations = createContext(null);

export function useCatalogPack(reportId) {
  const { lang } = useI18n();
  const [pack, setPack] = useState(null);
  useEffect(() => {
    if (!reportId || lang === 'ru') return undefined;
    let current = true;
    get(`/api/reports/${reportId}/catalog-translations/${lang}`)
      .then((data) => { if (current) setPack(data); })
      .catch(() => { if (current) setPack(null); });
    return () => { current = false; };
  }, [reportId, lang]);
  return lang !== 'ru' && pack?.language === lang && pack.report_id === reportId ? pack.items : null;
}

export const CatalogTranslations = Translations.Provider;

export function catalogText(items, kind, id, source) {
  const entry = items?.[`${kind}:${id}`];
  return entry && entry.source === source ? entry.text : source;
}

export function useCatalogText() {
  const items = useContext(Translations);
  return (kind, id, source) => catalogText(items, kind, id, source);
}
