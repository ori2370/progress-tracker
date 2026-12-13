(() => {
    const status = document.getElementById("workout-offline-status");
    if (!status) return;

    const store = globalThis.PTOfflineStore;

    function timeout(promise, milliseconds) {
        let timer;

        return Promise.race([
            promise,
            new Promise((resolve, reject) => {
                timer = setTimeout(() => {
                    reject(new Error("Offline preparation timed out."));
                }, milliseconds);
            }),
        ]).finally(() => clearTimeout(timer));
    }

    async function prepare() {
        if (!window.isSecureContext || !("serviceWorker" in navigator)) {
            throw new Error(
                "Offline support requires HTTPS or localhost.",
            );
        }

        if (!navigator.locks) {
            throw new Error(
                "This browser cannot coordinate offline preparation.",
            );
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
                const response = await fetch(status.dataset.snapshotUrl, {
                    credentials: "same-origin",
                    cache: "no-store",
                    signal: AbortSignal.timeout(15000),
                });

                if (response.status === 401) {
                    await store.lock();
                    throw new Error("Sign in again to prepare offline access.");
                }

                if (!response.ok) {
                    throw new Error("The server could not prepare this workout.");
                }

                const snapshot = await response.json();
                const accountId = snapshot.account.id;

                if (String(accountId) !== status.dataset.accountId) {
                    throw new Error("Your account changed. Reload this page.");
                }

                await store.activateAccount(accountId);

                const pending = await store.listOperations(accountId);

                if (pending.length) {
                    status.textContent =
                        "Pending offline entries are kept on this device. "
                        + "Sync them before refreshing the download.";
                    return;
                }

                const workoutId = Number(status.dataset.workoutId);

                if (!snapshot.active_workouts.some(
                    workout => workout.id === workoutId,
                )) {
                    throw new Error(
                        "This workout is no longer active. Reload this page.",
                    );
                }

                await store.saveSnapshot(snapshot);

                status.textContent =
                    "This workout is available offline on this device.";
            },
        );
    }

    prepare().catch(error => {
        console.warn("Workout offline preparation:", error);
        status.textContent =
            `${error.message} Offline preparation did not finish.`;
    });
})();