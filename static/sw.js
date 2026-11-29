/* MandiLink service worker: cache public price pages, never private pages.
 * Bump VERSION when the shell or caching rules change so old caches are removed.
 */
'use strict';

const VERSION = 'mandilink-v1';
const SHELL_CACHE = `${VERSION}-shell`;
const PRICE_CACHE = `${VERSION}-prices`;
const STATIC_CACHE = `${VERSION}-static`;
const KEEP = new Set([SHELL_CACHE, PRICE_CACHE, STATIC_CACHE]);

async function cacheUrls(cacheName, urls) {
  const cache = await caches.open(cacheName);
  const unique = [...new Set(urls)];
  await Promise.allSettled(
    unique.map(async (url) => {
      const response = await fetch(url, { cache: 'reload' });
      if (response && response.ok) {
        await cache.put(url, response.clone());
      }
    })
  );
}

async function clearOldCaches() {
  const names = await caches.keys();
  await Promise.all(
    names.filter((name) => name.startsWith('mandilink-') && !KEEP.has(name)).map((name) => caches.delete(name))
  );
}

function isPublicPage(path) {
  if (path.endsWith('.csv')) {
    return false;
  }
  return (
    path === '/' ||
    path === '/offline/' ||
    path === '/about/' ||
    path === '/compare/' ||
    path.startsWith('/prices/')
  );
}

async function networkFirst(request, cacheName) {
  const cache = await caches.open(cacheName);
  try {
    const response = await fetch(request);
    if (response && response.ok) {
      await cache.put(request, response.clone());
    }
    return response;
  } catch (error) {
    const cached = await cache.match(request);
    if (cached) {
      return cached;
    }
    if (request.mode === 'navigate') {
      const offline = await caches.match('/offline/');
      if (offline) {
        return offline;
      }
    }
    return Response.error();
  }
}

async function cacheFirst(request, cacheName) {
  const cache = await caches.open(cacheName);
  const cached = await cache.match(request);
  if (cached) {
    return cached;
  }
  const response = await fetch(request);
  if (response && response.ok) {
    await cache.put(request, response.clone());
  }
  return response;
}

self.addEventListener('install', (event) => {
  event.waitUntil(cacheUrls(SHELL_CACHE, ['/offline/']));
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(clearOldCaches().then(() => self.clients.claim()));
});

self.addEventListener('message', (event) => {
  if (event.data && event.data.type === 'PRECACHE' && Array.isArray(event.data.urls)) {
    event.waitUntil(cacheUrls(SHELL_CACHE, event.data.urls));
  }
});

self.addEventListener('fetch', (event) => {
  const request = event.request;
  if (request.method !== 'GET') {
    return;
  }

  const url = new URL(request.url);
  if (url.origin !== self.location.origin) {
    return;
  }

  if (isPublicPage(url.pathname)) {
    event.respondWith(networkFirst(request, PRICE_CACHE));
    return;
  }

  if (url.pathname === '/api/prices/trend/') {
    event.respondWith(networkFirst(request, PRICE_CACHE));
    return;
  }

  if (url.pathname.startsWith('/static/')) {
    event.respondWith(cacheFirst(request, STATIC_CACHE));
  }
});
