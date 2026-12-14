// {% load static %}
const CACHE_NAME = "progress-tracker-offline-shell-v22";
const CACHE_PREFIX = "progress-tracker-offline-shell-";
const PUBLIC_CACHE = "progress-tracker-offline-public-v1";
const STATIC_PREFIX = "{% get_static_prefix %}";

const OFFLINE_URL = "{% url 'tracking:gym-offline' %}";
const LOGIN_URL = "{% url 'tracking:login' %}";
const LOGOUT_URL = "{% url 'tracking:logout' %}";
const STORE_URL = "{% static 'tracking/offline_store.js' %}";

const ASSETS = [
    OFFLINE_URL,
    STORE_URL,
    "{% static 'tracking/offline_prepare.js' %}",
    "{% static 'tracking/offline_sync.js' %}",
    "{% static 'tracking/offline_regular_sets.js' %}",
    "{% static 'tracking/offline_workout_prepare.js' %}",
    "{% static 'tracking/workout_sets.js' %}",
    "{% static 'tracking/weight_basis_visibility.js' %}",
    "{% static 'tracking/workout_editor.js' %}",
    "{% static 'tracking/workout_exercise_actions.js' %}",
    "{% static 'tracking/css/base.css' %}",
    "{% static 'tracking/css/gym.css' %}",
    "{% static 'tracking/favicon.svg' %}",
    "{% static 'tracking/offline_workout_overview.js' %}",
];

importScripts(STORE_URL);

const assetURLs = new Set(
    ASSETS.map(path => new URL(path, self.location.origin).href),
);

function isWorkoutPath(path) {
    return /^\/gym\/workouts\/[1-9]\d*\/$/.test(path)
        || /^\/gym\/workout-exercises\/[1-9]\d*\/sets\/log\/$/.test(path);
}

async function lockAccount() {
    await self.PTOfflineStore.lock();

    const clients = await self.clients.matchAll();
    clients.forEach(client => {
        client.postMessage({ type: "offline-account-locked" });
    });
}

self.addEventListener("install", event => {
    event.waitUntil((async () => {
        const cache = await caches.open(CACHE_NAME);
        await cache.addAll(
            ASSETS.map(path => new Request(path, { cache: "reload" })),
        );
        await self.skipWaiting();
    })());
});

self.addEventListener("activate", event => {
    event.waitUntil((async () => {
        const names = await caches.keys();

        await Promise.all(
            names
                .filter(name =>
                    name.startsWith(CACHE_PREFIX)
                    && name !== CACHE_NAME,
                )
                .map(name => caches.delete(name)),
        );

        await self.clients.claim();
    })());
});

self.addEventListener("fetch", event => {
    const request = event.request;
    const url = new URL(request.url);

    if (url.origin !== self.location.origin) return;

    if (
        request.method === "POST"
        && [LOGIN_URL, LOGOUT_URL].includes(url.pathname)
    ) {
        event.respondWith((async () => {
            await lockAccount();
            return fetch(request);
        })());
        return;
    }

    if (request.method !== "GET") return;

    if (request.mode === "navigate" && isWorkoutPath(url.pathname)) {
        event.respondWith((async () => {
            try {
                const response = await fetch(request, {
                    signal: AbortSignal.timeout(5000),
                });

                if (
                    response.status === 401
                    || response.status === 403
                    || (
                        response.redirected
                        && new URL(response.url).pathname === LOGIN_URL
                    )
                ) {
                    await lockAccount();
                    return response;
                }

                if (response.status < 500) return response;
            } catch (error) {
                // A connection failure can use the account's saved page.
            }

            const page = await self.PTOfflineStore
                .getWorkoutPage(url.href)
                .catch(() => null);

            if (page) {
                const headers = new Headers(page.headers);
                headers.set("Content-Type", "text/html; charset=utf-8");
                headers.set("Cache-Control", "no-store");

                const html = page.html.replace(
                    /<html\b/i,
                    '<html data-tracker-offline="true"',
                );

                return new Response(html, { status: 200, headers });
            }

            return new Response(
                "This page is not downloaded on this device. "
                + "Reconnect and open the workout to prepare offline access.",
                {
                    status: 503,
                    headers: { "Content-Type": "text/plain; charset=utf-8" },
                },
            );
        })());
        return;
    }

    const publicAsset = url.pathname.startsWith(STATIC_PREFIX);

    if (!publicAsset && !assetURLs.has(url.href)) return;

    event.respondWith((async () => {
        const core = await caches.open(CACHE_NAME);
        const assets = await caches.open(PUBLIC_CACHE);

        const saved = await core.match(request)
            || await assets.match(request);

        if (saved && request.cache !== "reload") return saved;

        try {
            const response = await fetch(request, {
                signal: AbortSignal.timeout(8000),
            });

            if (
                response.ok
                && !response.redirected
                && response.type === "basic"
                && !response.headers.get("Content-Type")?.includes("text/html")
            ) {
                await assets.put(request, response.clone());
            }

            return response;
        } catch (error) {
            return saved || new Response(
                "An offline asset is unavailable. Reconnect and retry.",
                { status: 503 },
            );
        }
    })());
});