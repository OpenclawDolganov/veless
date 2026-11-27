import React from 'react';
import { createRoot } from 'react-dom/client';
import App from './App';
import './styles.css';

createRoot(document.getElementById('root')).render(<App />);

/* Телеметрия SPA (этап B): клиентские ошибки — на сервер, не более 10 за сессию
 * страницы, дубликаты по сообщению не отправляются. Ошибки телеметрии молчат. */
(function installErrorTelemetry() {
  const LIMIT = 10;
  let sent = 0;
  const seen = new Set();
  const send = (payload) => {
    try {
      if (sent >= LIMIT) return;
      const key = String(payload.message || '').slice(0, 200);
      if (seen.has(key)) return;
      seen.add(key);
      sent += 1;
      fetch('/api/telemetry/client-errors', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...payload, url: location.pathname, ts: new Date().toISOString() }),
        keepalive: true,
      }).catch(() => { /* сервер недоступен — неважно */ });
    } catch { /* телеметрия не должна ломать приложение */ }
  };
  window.addEventListener('error', (e) => send({
    message: e.message || 'window error',
    source: e.filename || '', lineno: e.lineno, colno: e.colno,
    stack: String((e.error && e.error.stack) || '').slice(0, 2000),
  }));
  window.addEventListener('unhandledrejection', (e) => send({
    kind: 'promise',
    message: `unhandledrejection: ${String((e.reason && e.reason.message) || e.reason).slice(0, 200)}`,
    stack: String((e.reason && e.reason.stack) || '').slice(0, 2000),
  }));
}());

/* PWA: сервис-воркер (кэш оболочки, network-first для API, фоновая синхронизация) */
if ('serviceWorker' in navigator) {
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('/sw.js').catch(() => { /* не PWA-окружение */ });
  });
}
