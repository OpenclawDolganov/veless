/* IndexedDB: офлайн-очередь фактов/перекличек + кэш последних ответов.
 * Руками, без библиотек: две «полки» — queue и cache.
 */
const DB_NAME = 'veles-offline';
const DB_VERSION = 1;

let dbPromise = null;

export function openDb() {
  if (dbPromise) return dbPromise;
  dbPromise = new Promise((resolve, reject) => {
    if (typeof indexedDB === 'undefined') { reject(new Error('IndexedDB недоступна')); return; }
    const req = indexedDB.open(DB_NAME, DB_VERSION);
    req.onupgradeneeded = () => {
      const db = req.result;
      if (!db.objectStoreNames.contains('queue')) {
        db.createObjectStore('queue', { keyPath: 'id', autoIncrement: true });
      }
      if (!db.objectStoreNames.contains('cache')) {
        db.createObjectStore('cache', { keyPath: 'key' });
      }
    };
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
  return dbPromise;
}

async function tx(store, mode, fn) {
  const db = await openDb();
  return new Promise((resolve, reject) => {
    const t = db.transaction(store, mode);
    const s = t.objectStore(store);
    let out;
    try { out = fn(s); } catch (e) { reject(e); return; }
    t.oncomplete = () => resolve(out && 'result' in out ? out.result : out);
    t.onerror = () => reject(t.error);
    t.onabort = () => reject(t.error || new Error('transaction aborted'));
  });
}

export const queueDb = {
  add: (rec) => tx('queue', 'readwrite', (s) => s.add({ ...rec, created: new Date().toISOString() })),
  all: () => tx('queue', 'readonly', (s) => s.getAll()),
  remove: (id) => tx('queue', 'readwrite', (s) => s.delete(id)),
  clear: () => tx('queue', 'readwrite', (s) => s.clear()),
  count: () => tx('queue', 'readonly', (s) => s.count()),
};

export const cacheDb = {
  set: (key, value) => tx('cache', 'readwrite', (s) => s.put({ key, value, at: new Date().toISOString() })),
  get: async (key) => {
    const rec = await tx('cache', 'readonly', (s) => s.get(key));
    return rec ? rec.value : null;
  },
  keys: () => tx('cache', 'readonly', (s) => s.getAllKeys()),
};
