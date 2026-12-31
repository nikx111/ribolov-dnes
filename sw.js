// Кълве ли?: works offline. The app shell is cached; the sea data always comes from the network when there is one.
const V = 'rv-mybo70qu', SHELL = ['./', 'index.html', 'manifest.json', 'icon.svg', 'icon-180.png', 'icon-512.png', ...['lefer', 'zargan', 'safrid', 'palamud', 'lavrak', 'karagyoz', 'popche', 'skorpid', 'kefal', 'vrana', 'kalkan'].map((k) => 'fish/' + k + '.jpg')];
const WAIT = 6000; // on a weak signal: after this long the saved copy is shown, the new one is saved when it comes
const bare = (url) => { const u = new URL(url); return u.origin + u.pathname; }; // one copy per file, without ?...
self.addEventListener('install', (e) => { e.waitUntil((async () => {
  const c = await caches.open(V); await c.addAll(SHELL);
  // what he has opened before (the sea, the 3D fish) stays available offline after an update too
  const old = new Set(); for (const k of await caches.keys()) if (k !== V) for (const r of await (await caches.open(k)).keys()) old.add(bare(r.url));
  for (const r of await c.keys()) old.delete(bare(r.url));
  await Promise.allSettled([...old].map((u) => c.add(u)));
  await self.skipWaiting();
})()); });
self.addEventListener('activate', (e) => { e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== V).map((k) => caches.delete(k)))).then(() => self.clients.claim())); });
self.addEventListener('fetch', (e) => {
  const u = new URL(e.request.url);
  if (u.origin !== location.origin || e.request.method !== 'GET') return; // the forecast APIs: straight to the network
  // network first; the saved copy when there is no answer, a late one or an error page
  const key = bare(e.request.url), net = fetch(e.request);
  e.waitUntil(net.then((r) => { if (r.status !== 200) return; const c = r.clone(); return caches.open(V).then((ca) => ca.put(key, c)); }).catch(() => 0));
  e.respondWith((async () => {
    let r = null; try { r = await Promise.race([net, new Promise((ok) => setTimeout(ok, WAIT))]); } catch {}
    if (r && r.ok) return r;
    return (await caches.match(key)) || r || net;
  })());
});
