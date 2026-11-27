/* Офлайн-очередь: факты, перекличка, техника и табель, введённые без связи.
 *
 * Записи хранятся в IndexedDB и уходят на сервер при появлении связи
 * (вручную кнопкой, по событию online или через Background Sync в SW).
 * Дедупликация — по client_uid, который сервер понимает как идемпотентный ключ.
 */
import { request, auth } from '../api';
import { queueDb } from './db';

export const uid = () => `f-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;

const listeners = new Set();
function emit() {
  window.dispatchEvent(new CustomEvent('veles:queue'));
  listeners.forEach((fn) => { try { fn(); } catch { /* noop */ } });
}
export const onQueueChange = (fn) => { listeners.add(fn); return () => listeners.delete(fn); };

export async function enqueue(op) {
  const id = await queueDb.add({
    kind: op.kind || 'request',
    title: op.title || op.path,
    method: op.method || 'POST',
    path: op.path,
    params: op.params || null,
    body: op.body || null,
    client_uid: op.client_uid || (op.body && op.body.client_uid) || null,
    error: null,
    tries: 0,
  });
  requestSync();
  emit();
  return id;
}

/* Идемпотентная постановка: если запись с таким client_uid уже в очереди — не дублируем. */
export async function enqueueOnce(op) {
  if (op.client_uid) {
    const items = await queueDb.all();
    const dup = items.find((i) => i.client_uid === op.client_uid);
    if (dup) return dup.id;
  }
  return enqueue(op);
}

export async function listQueue() {
  try { return await queueDb.all(); } catch { return []; }
}

export async function queueCount() {
  try { return await queueDb.count(); } catch { return 0; }
}

export async function removeItem(id) { await queueDb.remove(id); emit(); }
export async function retryItem(id) {
  const items = await queueDb.all();
  const it = items.find((i) => i.id === id);
  if (!it) return;
  it.error = null;
  await queueDb.add({ ...it });
  await queueDb.remove(id);
  emit();
}

function requestSync() {
  try {
    if ('serviceWorker' in navigator && 'SyncManager' in window) {
      navigator.serviceWorker.ready.then((reg) => reg.sync.register('veles-facts-sync')).catch(() => {});
    }
  } catch { /* noop */ }
}

/* Отправка очереди. Возвращает {sent, failed, offline}. */
export async function flushQueue() {
  const items = await listQueue();
  const pending = items.filter((i) => !i.error);
  if (!pending.length) return { sent: 0, failed: 0, offline: false };
  let sent = 0; let failed = 0; let offline = false;
  for (const it of pending) {
    try {
      await request(it.path, { method: it.method, body: it.body, params: it.params });
      await queueDb.remove(it.id);
      sent += 1;
    } catch (e) {
      if (e && e.status === 0) { offline = true; break; }
      failed += 1;
      await queueDb.add({ ...it, error: (e && e.message) || 'Ошибка', tries: (it.tries || 0) + 1 });
      await queueDb.remove(it.id);
    }
  }
  emit();
  if (sent) {
    // страницы перезагрузят данные без ручного «Обновить»
    window.dispatchEvent(new CustomEvent('veles:synced', { detail: { sent, failed } }));
  }
  return { sent, failed, offline };
}

export async function clearQueue() { await queueDb.clear(); emit(); }

if (typeof window !== 'undefined') {
  window.addEventListener('online', () => { flushQueue(); });
  /* Связь могла появиться, пока приложение было закрыто: при старте с непустой
   * очередью и действительным токеном отправляем накопленное сами. */
  setTimeout(() => {
    if (auth.token && navigator.onLine !== false) flushQueue().catch(() => {});
  }, 2500);
}
