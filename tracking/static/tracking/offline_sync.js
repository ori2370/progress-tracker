(() => {
    let running = null;

    async function fetchResponse(url, options = {}) {
        const response = await fetch(url, {
            ...options,
            credentials: "same-origin",
            cache: "no-store",
            signal: AbortSignal.timeout(15000),
        });

        if (response.status >= 400 && response.status < 500) {
            const data = await response.clone().json().catch(() => ({}));
            console.error(
                "Offline request rejected:",
                response.status,
                JSON.stringify(data),
            );
            if (response.status === 401) {
                await globalThis.PTOfflineStore.lock();
            }

            const error = new Error(
                data.message
                || (
                    response.status === 401
                        ? "Log in again to sync your pending entries."
                        : `Sync needs attention (${response.status}). `
                            + "Pending entries were kept."
                ),
            );

            error.pauseSync = true;
            throw error;
        }

        return response;
    }

    async function syncPending() {
        const store = globalThis.PTOfflineStore;
        const snapshot = await store.getActiveSnapshot();

        if (!snapshot) {
            throw new Error("Download your workout data first.");
        }

        const sessionResponse = await fetchResponse(
            "/gym/offline/session/",
        );

        if (sessionResponse.status === 401) {
            await store.lock();
            throw new Error(
                "Log in again to sync. Pending entries remain on this device.",
            );
        }

        if (!sessionResponse.ok) {
            throw new Error(
                "Could not verify your account. Pending entries were kept.",
            );
        }

        const session = await sessionResponse.json();
        const accountId = String(snapshot.account.id);

        if (String(session.account.id) !== accountId) {
            await store.lock();
            throw new Error(
                "The signed-in account changed. Pending entries were kept.",
            );
        }

        const csrfToken = sessionResponse.headers.get("X-CSRFToken");

        if (!csrfToken) {
            throw new Error("The server did not provide a sync token.");
        }

        let synced = 0;

        while (true) {
            const operations = await store.listOperations(accountId);
            const operation = operations[0];

            if (!operation) return { synced, pending: 0 };

            const payload = await store.prepareOperation(
                accountId,
                operation.operation_id,
            );
            const baseline = await store.getSnapshot(accountId);
            const expectedExercise = baseline?.active_workouts
                .find(workout => workout.id === operation.workout_id)
                ?.exercises.find(
                    exercise => exercise.id === operation.exercise_id,
                );

            if (!expectedExercise) {
                const error = new Error(
                    "The saved exercise baseline is unavailable. "
                    + "Pending changes have been kept.",
                );
                error.pauseSync = true;
                throw error;
            }

            const requestPayload = {
                action: "reconcile_sets",
                original: payload,
                expected_exercise: expectedExercise,
            };
            const response = await fetchResponse(
                "/gym/offline/sync/",
                {
                    method: "POST",
                    headers: {
                        "Content-Type": "application/json",
                        "X-CSRFToken": csrfToken,
                    },
                    body: JSON.stringify(requestPayload),
                },
            );

            if (response.status === 401) {
                await store.lock();
                throw new Error(
                    "Your session expired. Pending entries were kept.",
                );
            }

            if (response.status === 409) {
                const result = await response.json();

                throw new Error(
                    result.message
                    || "The workout changed on the server. "
                        + "Pending entries were kept for review.",
                );
            }

            if (!response.ok) {
                throw new Error(
                    `Sync was rejected (${response.status}). `
                    + "Pending entries were kept.",
                );
            }

            const result = await response.json();

            await store.acknowledgeOperation(
                accountId,
                operation.operation_id,
                result,
            );

            synced += 1;

            window.dispatchEvent(new CustomEvent(
                "pt-offline-sync-progress",
                { detail: { synced } },
            ));
        }
    }

    function run() {
        if (running) return running;

        if (!navigator.locks) {
            return Promise.reject(new Error(
                "This browser cannot coordinate offline syncing safely.",
            ));
        }

        running = navigator.locks.request(
            "progress-tracker-offline-sync",
            syncPending,
        ).finally(() => {
            running = null;
        });

        return running;
    }

    globalThis.PTOfflineSync = Object.freeze({ run });
})();