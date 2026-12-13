// SPDX-FileCopyrightText: 2026 yangbobo2021
// Generated with the current immutable build assets. Only /driver-kit/ is controlled.
const SHELL = "/driver-kit/"
const CACHE = "portfold-driver-__BUILD__"
const STATIC = __PAGES__

self.addEventListener("install", (event) => {
  event.waitUntil(
    (async () => {
      const cache = await caches.open(CACHE)
      await cache.addAll(
        [SHELL, ...STATIC].map(
          (path) => new Request(path, { credentials: "omit", cache: "reload", redirect: "error" }),
        ),
      )
    })(),
  )
})

self.addEventListener("activate", (event) => {
  event.waitUntil(
    (async () => {
      for (const name of await caches.keys()) {
        if (name.startsWith("portfold-driver-") && name !== CACHE) await caches.delete(name)
      }
      await self.clients.claim()
    })(),
  )
})

self.addEventListener("fetch", (event) => {
  const u = new URL(event.request.url)
  if (u.origin !== self.location.origin || event.request.method !== "GET") return
  if (u.pathname !== SHELL && !STATIC.includes(u.pathname)) return
  event.respondWith(
    (async () => {
      const cache = await caches.open(CACHE)
      return (await cache.match(u.pathname)) || fetch(event.request)
    })(),
  )
})
