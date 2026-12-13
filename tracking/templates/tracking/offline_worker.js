//{% load static %}
const CACHE_NAME = "progress-tracker-offline-shell-v6";
const CACHE_PREFIX = "progress-tracker-offline-shell-";

const OFFLINE_URL = "{% url 'tracking:gym-offline' %}";
const LOGOUT_URL = "{% url 'tracking:logout' %}";
const STORE_URL = "{% static 'tracking/offline_store.js' %}";

const ASSETS = [
    OFFLINE_URL,
    STORE_URL,
    "{% static 'tracking/offline_prepare.js' %}",
    "{% static 'tracking/offline_sync.js' %}",
    "{% static 'tracking/css/base.css' %}",
    "{% static 'tracking/css/gym.css' %}",
    "{% static 'tracking/favicon.svg' %}",
    "{% static 'tracking/offline_workouts.js' %}",
];

importScripts(STORE_URL);

const assetURLs = new Set(
    ASSETS.map(path => new URL(path, self.location.origin).href)
);

self.addEventListener("install", event => {
    event.waitUntil((async () => {
        const cache = await caches.open(CACHE_NAME);
        await cache.addAll(ASSETS);
        await self.skipWaiting();
    })());
});

self.addEventListener("activate", event => {
    event.waitUntil((async () => {
        const names = await caches.keys();
        await Promise.all(
            names
                .filter(name => (
                    name.startsWith(CACHE_PREFIX)
                    && name !== CACHE_NAME
                ))
                .map(name => caches.delete(name))
        );
        await self.clients.claim();
    })());
});

self.addEventListener("fetch", event => {
    const request = event.request;
    const url = new URL(request.url);

    if (url.origin !== self.location.origin) return;

    if (request.method === "POST" && url.pathname === LOGOUT_URL) {
        event.respondWith((async () => {
            const response = await fetch(request);

            if (response.ok) {
                await self.PTOfflineStore.lock();

                const clients = await self.clients.matchAll();
                clients.forEach(client => {
                    client.postMessage({ type: "offline-account-locked" });
                });
            }

            return response;
        })());
        return;
    }

    if (request.method !== "GET") return;
    const isWorkoutNavigation = (
        request.mode === "navigate"
        && /^\/gym\/workouts\/\d+\/$/.test(url.pathname)
    );

    if (isWorkoutNavigation) {
        event.respondWith((async () => {
            try {
                const response = await fetch(request, {
                    signal: AbortSignal.timeout(5000),
                });

                if (response.status < 500) return response;
            } catch (error) {
                // A network failure opens the public shell with local data.
            }

            const cache = await caches.open(CACHE_NAME);
            const shell = await cache.match(OFFLINE_URL);

            return shell || new Response(
                "This device has not finished preparing offline access.",
                {
                    status: 503,
                    headers: { "Content-Type": "text/plain" },
                },
            );
        })());

        return;
    }
    // Never cache account APIs or other authenticated HTML pages.
    if (!assetURLs.has(url.href)) return;

    event.respondWith((async () => {
        const cache = await caches.open(CACHE_NAME);
        const saved = await cache.match(request);

        if (saved) return saved;

        try {
            const response = await fetch(request, {
                signal: AbortSignal.timeout(8000),
            });

            if (response.ok && response.type === "basic") {
                await cache.put(request, response.clone());
            }

            return response;
        } catch (error) {
            return new Response(
                "Offline preparation is incomplete. Reconnect and try again.",
                {
                    status: 503,
                    headers: { "Content-Type": "text/plain" },
                },
            );
        }
    })());
});