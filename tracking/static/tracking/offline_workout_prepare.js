(() => {
    const status = document.getElementById("workout-offline-status");
    if (!status) return;

    const store = globalThis.PTOfflineStore;
    const accountId = status.dataset.accountId;
    const workoutId = Number(status.dataset.workoutId);
    const PUBLIC_CACHE = "progress-tracker-offline-public-v1";
    const cachedNavigation =
        document.documentElement.hasAttribute("data-tracker-offline");

    function timeout(promise, milliseconds) {
        let timer;

        return Promise.race([
            promise,
            new Promise((resolve, reject) => {
                timer = setTimeout(
                    () => reject(new Error("Offline preparation timed out.")),
                    milliseconds,
                );
            }),
        ]).finally(() => clearTimeout(timer));
    }

    function lockScreen() {
        const message = document.createElement("p");
        message.textContent =
            "This account is locked on this device. Sign in again.";

        const link = document.createElement("a");
        link.href = "/account/login/";
        link.textContent = "Log in";

        document.body.replaceChildren(message, link);
    }

    navigator.serviceWorker?.addEventListener("message", event => {
        if (event.data?.type === "offline-account-locked") {
            lockScreen();
        }
    });

    async function fetchOnline(url, options = {}) {
        const response = await fetch(url, {
            credentials: "same-origin",
            cache: "no-store",
            signal: AbortSignal.timeout(15000),
            ...options,
        });

        if (
            response.status === 401
            || (
                response.redirected
                && new URL(response.url).pathname === "/account/login/"
            )
        ) {
            await store.lock();
            lockScreen();
            throw new Error("Sign in again to prepare offline access.");
        }

        if (!response.ok) {
            throw new Error(`Offline preparation failed (${response.status}).`);
        }

        return response;
    }

    async function savePages(workout) {
        const paths = [
            `/gym/workouts/${workout.id}/`,
            ...workout.exercises.map(exercise =>
                `/gym/workout-exercises/${exercise.id}/sets/log/`,
            ),
        ];

        if (
            /^\/gym\/workout-exercises\/\d+\/sets\/log\/$/.test(
                location.pathname,
            )
            && new URLSearchParams(location.search).get("extra") === "1"
        ) {
            paths.push(`${location.pathname}?extra=1`);
        }

        const assets = await caches.open(PUBLIC_CACHE);
        const downloadedAssets = new Set();

        async function savePage(path) {
            const response = await fetchOnline(path);

            if (
                response.headers.get("X-Tracker-Offline-Account") !== accountId
                || Number(
                    response.headers.get("X-Tracker-Offline-Workout"),
                ) !== workoutId
            ) {
                throw new Error(
                    "A workout page was not eligible for offline storage.",
                );
            }

            const html = await response.text();
            const documentCopy = new DOMParser().parseFromString(
                html,
                "text/html",
            );

            const urls = [
                ...documentCopy.querySelectorAll(
                    'script[src], link[rel="stylesheet"][href], '
                    + 'link[rel="icon"][href]',
                ),
            ].map(node => new URL(
                node.getAttribute("src") || node.getAttribute("href"),
                response.url,
            )).filter(url =>
                url.origin === location.origin
                && url.pathname.startsWith("/static/"),
            );

            for (const url of urls) {
                if (downloadedAssets.has(url.href)) continue;
                downloadedAssets.add(url.href);

                const asset = await fetchOnline(url.href, {
                    cache: "reload",
                });

                if (asset.headers.get("Content-Type")?.includes("text/html")) {
                    throw new Error("An offline asset returned an HTML page.");
                }

                await assets.put(url.href, asset);
            }

            const headers = [];

            for (const name of [
                "Content-Type",
                "Content-Security-Policy",
                "Content-Security-Policy-Report-Only",
                "Referrer-Policy",
                "X-Content-Type-Options",
            ]) {
                const value = response.headers.get(name);
                if (value) headers.push([name, value]);
            }

            await store.saveWorkoutPage(accountId, path, {
                accountId,
                workoutId,
                html,
                headers,
            });
        }

        // Keep requests bounded rather than fetching every exercise at once.
        for (let index = 0; index < paths.length; index += 3) {
            await Promise.all(paths.slice(index, index + 3).map(savePage));
        }
    }

    async function prepare() {
        if (!window.isSecureContext || !("serviceWorker" in navigator)) {
            throw new Error("Offline support requires HTTPS or localhost.");
        }

        if (!navigator.locks) {
            throw new Error("This browser cannot coordinate offline preparation.");
        }

        const existing = await navigator.serviceWorker.getRegistration("/");

        if (!existing?.active) {
            await timeout(
                navigator.serviceWorker.register(
                    status.dataset.workerUrl,
                    { scope: "/", updateViaCache: "none" },
                ),
                20000,
            );
            await timeout(navigator.serviceWorker.ready, 20000);
        } else {
            existing.update().catch(console.warn);
        }

        await navigator.locks.request(
            "progress-tracker-offline-sync",
            async () => {
                const response = await fetchOnline(status.dataset.snapshotUrl);
                const snapshot = await response.json();

                if (String(snapshot.account.id) !== accountId) {
                    await store.lock();
                    lockScreen();
                    throw new Error("Your account changed.");
                }

                await store.activateAccount(accountId);

                const pending = await store.listOperations(accountId);

                if (!pending.length) {
                    await store.saveSnapshot(snapshot);
                }

                const workout = snapshot.active_workouts.find(
                    entry => entry.id === workoutId,
                );

                if (!workout) {
                    throw new Error("This workout is no longer active.");
                }

                status.textContent = "Saving workout pages for offline access…";
                await savePages(workout);

                document.documentElement.removeAttribute(
                    "data-tracker-offline",
                );

                status.textContent =
                    "This workout and its exercise pages are available offline.";
            },
        );
    }

    if (cachedNavigation) {
        status.textContent =
            "Offline. Your saved entries and pending changes are on this device.";
    }

    const preparation = prepare().then(
        () => true,
        error => {
            console.warn("Workout offline preparation:", error);

            status.textContent = cachedNavigation
                ? "Offline. Keep logging; pending changes stay on this device."
                : `${error.message} Offline preparation did not finish.`;

            return false;
        },
    );
    globalThis.PTWorkoutOfflinePrepared = preparation;
    globalThis.PTWorkoutOfflineReady = (async () => {
        const snapshot = await store.getActiveSnapshot();

        if (
            String(snapshot?.account.id) === accountId
            && snapshot.active_workouts.some(
                workout => workout.id === workoutId,
            )
        ) {
            return true;
        }

        return preparation;
    })().catch(() => false);
})();