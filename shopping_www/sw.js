// Lets the list open in a shop with no signal: newest page when online, last page when not.
self.addEventListener('install', function (e) {
  self.skipWaiting();
  // save a copy on the very first visit, not only from the second one
  e.waitUntil(caches.open('shop').then(function (c) { return c.add(new Request(self.registration.scope, { cache: 'no-cache' })); }));
});
self.addEventListener('activate', function (e) { e.waitUntil(self.clients.claim()); });
self.addEventListener('fetch', function (e) {
  if (e.request.method !== 'GET' || e.request.mode !== 'navigate') return;
  e.respondWith((async function () {
    var c = await caches.open('shop'), key = self.registration.scope, ctl = new AbortController();
    var t = setTimeout(function () { ctl.abort(); }, 6000);
    try {
      var r = await fetch(key, { signal: ctl.signal, cache: 'no-cache' });
      if (!r.ok) throw new Error(r.status);
      await c.put(key, r.clone());
      return r;
    } catch (x) {
      return (await c.match(key)) || new Response('No connection yet. Please try again.', { status: 503 });
    } finally { clearTimeout(t); }
  })());
});
