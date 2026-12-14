(() => {
    const DATABASE = "progress-tracker-offline";
    const VERSION = 3;

    const openDatabase = () => new Promise((resolve, reject) => {
        const request = indexedDB.open(DATABASE, VERSION);

        request.onupgradeneeded = () => {
            const db = request.result;

            for (const name of [
                "snapshots",
                "meta",
                "operations",
                "pages",
            ]) {
                if (!db.objectStoreNames.contains(name)) {
                    db.createObjectStore(name);
                }
            }
        };

        request.onsuccess = () => {
            const db = request.result;
            db.onversionchange = () => db.close();
            resolve(db);
        };

        request.onerror = () => reject(request.error);
        request.onblocked = () => reject(
            new Error("Close other Progress Tracker tabs and reload."),
        );
    });

    const transact = async (names, mode, work) => {
        const db = await openDatabase();

        return new Promise((resolve, reject) => {
            const transaction = db.transaction(names, mode);
            let result;
            let failure;

            const finish = value => {
                result = value;
            };

            const fail = error => {
                failure = error;
                transaction.abort();
            };

            transaction.oncomplete = () => {
                db.close();
                resolve(result);
            };

            transaction.onabort = () => {
                db.close();
                reject(
                    failure
                    || transaction.error
                    || new Error("Device storage operation failed."),
                );
            };

            try {
                work(transaction, finish, fail);
            } catch (error) {
                fail(error);
            }
        });
    };

    const read = (name, key) => transact(
        [name],
        "readonly",
        (transaction, finish) => {
            const request = transaction.objectStore(name).get(key);
            request.onsuccess = () => finish(request.result);
        },
    );

    const write = (name, key, value) => transact(
        [name],
        "readwrite",
        transaction => {
            transaction.objectStore(name).put(value, key);
        },
    );

    const operationKey = (accountId, operationId) =>
        `${accountId}:${operationId}`;

    const findExercise = (snapshot, exerciseId) => {
        for (const workout of snapshot?.active_workouts || []) {
            const exercise = workout.exercises.find(
                entry => entry.id === exerciseId,
            );

            if (exercise) return { workout, exercise };
        }

        throw new Error(
            "This exercise is not in a downloaded active workout.",
        );
    };
    const workoutPagePath = path => {
        const url = new URL(path, globalThis.location.origin);

        if (
            url.origin !== globalThis.location.origin
            || !(
                /^\/gym\/workouts\/[1-9]\d*\/$/.test(url.pathname)
                || /^\/gym\/workout-exercises\/[1-9]\d*\/sets\/log\/$/
                    .test(url.pathname)
            )
        ) {
            throw new Error("This page is not eligible for offline storage.");
        }

        return url.pathname + (
            url.searchParams.get("extra") === "1" ? "?extra=1" : ""
        );
    };
    const projectExercise = (exercise, operations) => {
        const pending = operations
            .filter(operation => operation.exercise_id === exercise.id)
            .sort((a, b) => a.sequence - b.sequence);

        const deletedIds = new Set(
            pending
                .filter(operation => operation.kind === "delete_sets")
                .flatMap(operation => operation.set_ids),
        );

        let inclusion = exercise.inclusion;

        const sets = exercise.sets
            .filter(entry => !deletedIds.has(entry.id))
            .map(entry => ({ ...entry }));

        for (const operation of pending) {
            if (operation.kind === "set_inclusion") {
                inclusion = operation.inclusion;
            }

            operation.sets.forEach((entry, index) => {
                if ((operation.cancelled_indices || []).includes(index)) {
                    return;
                }

                sets.push({
                    ...entry,
                    pending: true,
                    operationId: operation.operation_id,
                    entryIndex: index,
                });
            });
        }

        return {
            inclusion,
            sets,
            hasPending: pending.length > 0,
        };
    };
    const store = {
        saveWorkoutPage(accountId, path, page) {
            const account = String(accountId);
            const pathname = workoutPagePath(path);

            if (
                String(page.accountId) !== account
                || !Number.isSafeInteger(page.workoutId)
                || page.workoutId < 1
                || typeof page.html !== "string"
                || !page.html.trim()
                || !Array.isArray(page.headers)
            ) {
                return Promise.reject(
                    new Error("Invalid offline page."),
                );
            }

            return transact(
                ["meta", "pages"],
                "readwrite",
                (transaction, finish, fail) => {
                    const request = transaction
                        .objectStore("meta")
                        .get("activeAccount");

                    request.onsuccess = () => {
                        if (request.result !== account) {
                            fail(new Error(
                                "The active account changed during preparation.",
                            ));
                            return;
                        }

                        transaction.objectStore("pages").put(
                            {
                                accountId: account,
                                workoutId: page.workoutId,
                                html: page.html,
                                headers: page.headers,
                                savedAt: new Date().toISOString(),
                            },
                            `${account}:${pathname}`,
                        );
                    };
                },
            );
        },

        getWorkoutPage(path) {
            const pathname = workoutPagePath(path);

            return transact(
                ["meta", "snapshots", "pages"],
                "readonly",
                (transaction, finish) => {
                    const activeRequest = transaction
                        .objectStore("meta")
                        .get("activeAccount");

                    activeRequest.onsuccess = () => {
                        const account = activeRequest.result;

                        if (!account) {
                            finish(null);
                            return;
                        }

                        const snapshotRequest = transaction
                            .objectStore("snapshots")
                            .get(account);

                        snapshotRequest.onsuccess = () => {
                            const snapshot = snapshotRequest.result;

                            if (
                                String(snapshot?.account.id) !== account
                            ) {
                                finish(null);
                                return;
                            }

                            const pageRequest = transaction
                                .objectStore("pages")
                                .get(`${account}:${pathname}`);

                            pageRequest.onsuccess = () => {
                                const page = pageRequest.result;

                                const available = page
                                    && page.accountId === account
                                    && snapshot.active_workouts.some(
                                        workout =>
                                            workout.id === page.workoutId,
                                    );

                                finish(available ? page : null);
                            };
                        };
                    };
                },
            );
        },
        async saveSnapshot(snapshot) {
            if (
                snapshot?.schema_version !== 1
                || !snapshot.account?.id
                || !Array.isArray(snapshot.definitions)
                || !Array.isArray(snapshot.routines)
                || !Array.isArray(snapshot.active_workouts)
                || !Array.isArray(snapshot.recent_workouts)
            ) {
                throw new Error("Unsupported offline download.");
            }

            const account = String(snapshot.account.id);

            await transact(
                ["snapshots", "operations"],
                "readwrite",
                (transaction, finish, fail) => {
                    const request = transaction
                        .objectStore("operations")
                        .getAll();

                    request.onsuccess = () => {
                        const hasPending = request.result.some(
                            entry => entry.account_id === account,
                        );

                        if (hasPending) {
                            fail(new Error(
                                "Sync pending entries before refreshing "
                                + "the offline download.",
                            ));
                            return;
                        }

                        transaction.objectStore("snapshots").put(
                            snapshot,
                            account,
                        );
                    };
                },
            );
        },

        activateAccount(accountId) {
            return write("meta", "activeAccount", String(accountId));
        },

        lock() {
            return write("meta", "activeAccount", null);
        },

        getSnapshot(accountId) {
            return read("snapshots", String(accountId));
        },

        async getActiveSnapshot() {
            const accountId = await read("meta", "activeAccount");
            return accountId ? store.getSnapshot(accountId) : null;
        },
        projectExercise(exercise, operations) {
            return projectExercise(exercise, operations);
        },

        enqueueInclusion(accountId, exerciseId, inclusion) {
            const account = String(accountId);

            if (!["included", "omitted", "skipped"].includes(inclusion)) {
                return Promise.reject(
                    new Error("Choose a valid exercise action."),
                );
            }

            return transact(
                ["meta", "snapshots", "operations"],
                "readwrite",
                (transaction, finish, fail) => {
                    const meta = transaction.objectStore("meta");
                    const operations = transaction.objectStore("operations");

                    const activeRequest = meta.get("activeAccount");

                    activeRequest.onsuccess = () => {
                        if (activeRequest.result !== account) {
                            fail(new Error("The active account changed."));
                            return;
                        }

                        const snapshotRequest = transaction
                            .objectStore("snapshots")
                            .get(account);

                        snapshotRequest.onsuccess = () => {
                            let workout;
                            let exercise;

                            try {
                                ({ workout, exercise } = findExercise(
                                    snapshotRequest.result,
                                    exerciseId,
                                ));
                            } catch (error) {
                                fail(error);
                                return;
                            }

                            const pendingRequest = operations.getAll();

                            pendingRequest.onsuccess = () => {
                                const pending = pendingRequest.result.filter(
                                    operation => operation.account_id === account,
                                );

                                const projected = projectExercise(
                                    exercise,
                                    pending,
                                );

                                if (projected.sets.length) {
                                    fail(new Error(
                                        "This exercise has recorded entries. "
                                        + "Remove them before skipping or hiding it.",
                                    ));
                                    return;
                                }

                                if (projected.inclusion === inclusion) {
                                    finish();
                                    return;
                                }

                                const sequenceRequest = meta.get(
                                    `sequence:${account}`,
                                );

                                sequenceRequest.onsuccess = () => {
                                    const sequence =
                                        (sequenceRequest.result || 0) + 1;
                                    const operationId = crypto.randomUUID();

                                    meta.put(sequence, `sequence:${account}`);

                                    operations.add(
                                        {
                                            account_id: account,
                                            operation_id: operationId,
                                            kind: "set_inclusion",
                                            inclusion,
                                            sequence,
                                            workout_id: workout.id,
                                            exercise_id: exerciseId,
                                            sets: [],
                                            payload: null,
                                            created_at:
                                                new Date().toISOString(),
                                        },
                                        operationKey(account, operationId),
                                    );

                                    finish();
                                };
                            };
                        };
                    };
                },
            );
        },
        enqueueSets(accountId, exerciseId, sets) {
            const account = String(accountId);

            if (!Array.isArray(sets) || !sets.length || sets.length > 20) {
                return Promise.reject(
                    new Error("Save between 1 and 20 entries at a time."),
                );
            }

            return transact(
                ["meta", "snapshots", "operations"],
                "readwrite",
                (transaction, finish, fail) => {
                    const meta = transaction.objectStore("meta");
                    const operations = transaction.objectStore("operations");
                    const activeRequest = meta.get("activeAccount");

                    activeRequest.onsuccess = () => {
                        if (activeRequest.result !== account) {
                            fail(new Error("The active account changed."));
                            return;
                        }

                        const snapshotRequest = transaction
                            .objectStore("snapshots")
                            .get(account);

                        snapshotRequest.onsuccess = () => {
                            let workout;
                            let exercise;

                            try {
                                ({ workout, exercise } = findExercise(
                                    snapshotRequest.result,
                                    exerciseId,
                                ));
                            } catch (error) {
                                fail(error);
                                return;
                            }

                            const pendingRequest = operations.getAll();

                            pendingRequest.onsuccess = () => {
                                const pending = pendingRequest.result.filter(
                                    operation => operation.account_id === account,
                                );
                                const projected = projectExercise(
                                    exercise,
                                    pending,
                                );

                                if (projected.inclusion !== "included") {
                                    fail(new Error(
                                        "Restore this exercise before logging entries.",
                                    ));
                                    return;
                                }

                                const sequenceRequest = meta.get(
                                    `sequence:${account}`,
                                );

                                sequenceRequest.onsuccess = () => {
                                    const sequence =
                                        (sequenceRequest.result || 0) + 1;
                                    const operationId = crypto.randomUUID();

                                    meta.put(sequence, `sequence:${account}`);
                                    const operation = {
                                        account_id: account,
                                        operation_id: operationId,
                                        kind: "add_sets",
                                        sequence,
                                        workout_id: workout.id,
                                        exercise_id: exerciseId,
                                        sets: structuredClone(sets),
                                        payload: null,
                                        created_at: new Date().toISOString(),
                                    };

                                    operations.add(
                                        operation,
                                        operationKey(account, operationId),
                                    );
                                    finish(operation);
                                };
                            };
                        };
                    };
                },
            );
        },


        listOperations(accountId) {
            const account = String(accountId);

            return transact(
                ["operations"],
                "readonly",
                (transaction, finish) => {
                    const request = transaction
                        .objectStore("operations")
                        .getAll();

                    request.onsuccess = () => finish(
                        request.result
                            .filter(entry => entry.account_id === account)
                            .sort((a, b) => a.sequence - b.sequence),
                    );
                },
            );
        },
        enqueueSetDeletion(accountId, exerciseId, setId) {
            const account = String(accountId);

            return transact(
                ["meta", "snapshots", "operations"],
                "readwrite",
                (transaction, finish, fail) => {
                    const meta = transaction.objectStore("meta");
                    const operations = transaction.objectStore("operations");
                    const activeRequest = meta.get("activeAccount");

                    activeRequest.onsuccess = () => {
                        if (activeRequest.result !== account) {
                            fail(new Error("The active account changed."));
                            return;
                        }

                        const snapshotRequest = transaction
                            .objectStore("snapshots")
                            .get(account);

                        snapshotRequest.onsuccess = () => {
                            try {
                                const { workout, exercise } = findExercise(
                                    snapshotRequest.result,
                                    exerciseId,
                                );

                                if (!exercise.sets.some(
                                    entry => entry.id === setId,
                                )) {
                                    fail(new Error(
                                        "This recorded entry is unavailable locally.",
                                    ));
                                    return;
                                }

                                const pendingRequest = operations.getAll();

                                pendingRequest.onsuccess = () => {
                                    const alreadyQueued =
                                        pendingRequest.result.some(operation =>
                                            operation.account_id === account
                                            && operation.kind === "delete_sets"
                                            && operation.set_ids.includes(setId),
                                        );

                                    if (alreadyQueued) {
                                        finish();
                                        return;
                                    }

                                    const sequenceRequest = meta.get(
                                        `sequence:${account}`,
                                    );

                                    sequenceRequest.onsuccess = () => {
                                        const sequence =
                                            (sequenceRequest.result || 0) + 1;
                                        const operationId = crypto.randomUUID();

                                        meta.put(
                                            sequence,
                                            `sequence:${account}`,
                                        );

                                        operations.add(
                                            {
                                                account_id: account,
                                                operation_id: operationId,
                                                kind: "delete_sets",
                                                sequence,
                                                workout_id: workout.id,
                                                exercise_id: exerciseId,
                                                set_ids: [setId],
                                                sets: [],
                                                payload: null,
                                                created_at:
                                                    new Date().toISOString(),
                                            },
                                            operationKey(account, operationId),
                                        );

                                        finish();
                                    };
                                };
                            } catch (error) {
                                fail(error);
                            }
                        };
                    };
                },
            );
        },
        cancelPendingEntry(accountId, operationId, entryIndex) {
            const account = String(accountId);

            return transact(
                ["meta", "operations"],
                "readwrite",
                (transaction, finish, fail) => {
                    const operations = transaction.objectStore("operations");
                    const activeRequest = transaction
                        .objectStore("meta")
                        .get("activeAccount");

                    activeRequest.onsuccess = () => {
                        if (activeRequest.result !== account) {
                            fail(new Error("The active account changed."));
                            return;
                        }

                        const key = operationKey(account, operationId);
                        const request = operations.get(key);

                        request.onsuccess = () => {
                            const operation = request.result;

                            if (!operation) {
                                fail(new Error(
                                    "This entry has already synced. "
                                    + "Delete it from the recorded entries.",
                                ));
                                return;
                            }

                            if (
                                operation.kind === "delete_sets"
                                || !Number.isInteger(entryIndex)
                                || entryIndex < 0
                                || entryIndex >= operation.sets.length
                            ) {
                                fail(new Error("This pending entry is invalid."));
                                return;
                            }

                            const cancelled = new Set(
                                operation.cancelled_indices || [],
                            );
                            cancelled.add(entryIndex);

                            if (
                                !operation.payload
                                && cancelled.size === operation.sets.length
                            ) {
                                operations.delete(key);
                            } else {
                                operation.cancelled_indices =
                                    [...cancelled].sort((a, b) => a - b);
                                operations.put(operation, key);
                            }

                            finish();
                        };
                    };
                },
            );
        },
        prepareOperation(accountId, operationId) {
            const account = String(accountId);

            return transact(
                ["meta", "snapshots", "operations"],
                "readwrite",
                (transaction, finish, fail) => {
                    const operations = transaction.objectStore("operations");
                    const activeRequest = transaction
                        .objectStore("meta")
                        .get("activeAccount");

                    activeRequest.onsuccess = () => {
                        if (activeRequest.result !== account) {
                            fail(new Error("The active account changed."));
                            return;
                        }

                        const allRequest = operations.getAll();

                        allRequest.onsuccess = () => {
                            const pending = allRequest.result
                                .filter(entry => entry.account_id === account)
                                .sort((a, b) => a.sequence - b.sequence);

                            const operation = pending[0];

                            if (operation?.operation_id !== operationId) {
                                fail(new Error(
                                    "Earlier pending entries must sync first.",
                                ));
                                return;
                            }

                            // Once prepared, retries must use identical data.
                            if (operation.payload) {
                                finish(operation.payload);
                                return;
                            }

                            const snapshotRequest = transaction
                                .objectStore("snapshots")
                                .get(account);

                            snapshotRequest.onsuccess = () => {
                                try {
                                    const { workout } = findExercise(
                                        snapshotRequest.result,
                                        operation.exercise_id,
                                    );

                                    const action = [
                                        "delete_sets",
                                        "set_inclusion",
                                    ].includes(operation.kind)
                                        ? operation.kind
                                        : "add_sets";

                                    operation.payload = {
                                        action,
                                        operation_id: operation.operation_id,
                                        account_id: account,
                                        exercise_id: operation.exercise_id,
                                        base_fingerprint: workout.fingerprint,
                                    };

                                    if (action === "delete_sets") {
                                        operation.payload.set_ids =
                                            operation.set_ids;
                                    } else if (action === "set_inclusion") {
                                        operation.payload.inclusion =
                                            operation.inclusion;
                                    } else {
                                        operation.payload.sets = operation.sets;
                                    }

                                    operations.put(
                                        operation,
                                        operationKey(account, operationId),
                                    );

                                    finish(operation.payload);
                                } catch (error) {
                                    fail(error);
                                }
                            };
                        };
                    };
                },
            );
        },

        acknowledgeOperation(accountId, operationId, response) {
            const account = String(accountId);

            return transact(
                ["snapshots", "operations"],
                "readwrite",
                (transaction, finish, fail) => {
                    const operations = transaction.objectStore("operations");
                    const snapshots = transaction.objectStore("snapshots");
                    const key = operationKey(account, operationId);
                    const operationRequest = operations.get(key);

                    operationRequest.onsuccess = () => {
                        const operation = operationRequest.result;

                        if (!operation) {
                            finish();
                            return;
                        }

                        if (
                            response.operation_id !== operationId
                            || response.exercise_id !== operation.exercise_id
                            || response.workout_id !== operation.workout_id
                            || !/^[a-f0-9]{64}$/.test(
                                response.workout_fingerprint || "",
                            )
                        ) {
                            fail(new Error("Unexpected sync response."));
                            return;
                        }
                        if (
                            operation.kind === "set_inclusion"
                            && (
                                response.exercise_inclusion !== operation.inclusion
                                || !response.workout
                            )
                        ) {
                            fail(new Error(
                                "Unexpected exercise-change acknowledgement.",
                            ));
                            return;
                        }
                        const deleting = operation.kind === "delete_sets";

                        if (deleting) {
                            if (
                                !Array.isArray(response.remaining_sets)
                                || !Array.isArray(response.deleted_set_ids)
                                || response.deleted_set_ids.length
                                    !== operation.set_ids.length
                                || !operation.set_ids.every(
                                    id => response.deleted_set_ids.includes(id),
                                )
                            ) {
                                fail(new Error(
                                    "Unexpected deletion response.",
                                ));
                                return;
                            }
                        } else if (
                            !Array.isArray(response.created_sets)
                            || response.created_sets.length
                                !== operation.sets.length
                        ) {
                            fail(new Error("Unexpected save response."));
                            return;
                        }

                        const snapshotRequest = snapshots.get(account);

                        snapshotRequest.onsuccess = () => {
                            try {
                                const snapshot = snapshotRequest.result;
                                if (response.workout) {
                                    const index = snapshot.active_workouts
                                        .findIndex(entry =>
                                            entry.id === operation.workout_id,
                                        );

                                    if (
                                        index < 0
                                        || response.workout.id
                                            !== operation.workout_id
                                        || !Array.isArray(
                                            response.workout.exercises,
                                        )
                                    ) {
                                        throw new Error(
                                            "Unexpected workout acknowledgement.",
                                        );
                                    }

                                    snapshot.active_workouts[index] =
                                        structuredClone(response.workout);
                                }
                                const { workout, exercise } = findExercise(
                                    snapshot,
                                    operation.exercise_id,
                                );

                                if (deleting) {
                                    exercise.sets = response.remaining_sets;
                                } else {
                                    const cancelled = new Set(
                                        operation.cancelled_indices || [],
                                    );
                                    const deleteIds = [];
                                    const existingIds = new Set(
                                        exercise.sets.map(entry => entry.id),
                                    );

                                    response.created_sets.forEach(
                                        (entry, index) => {
                                            if (cancelled.has(index)) {
                                                deleteIds.push(entry.id);
                                            } else if (
                                                !existingIds.has(entry.id)
                                            ) {
                                                exercise.sets.push(entry);
                                                existingIds.add(entry.id);
                                            }
                                        },
                                    );

                                    if (deleteIds.length) {
                                        exercise.sets = exercise.sets.filter(
                                            entry => !deleteIds.includes(entry.id),
                                        );

                                        const deletionId = crypto.randomUUID();

                                        operations.add(
                                            {
                                                account_id: account,
                                                operation_id: deletionId,
                                                kind: "delete_sets",
                                                // Run before later saves.
                                                sequence: operation.sequence,
                                                workout_id: operation.workout_id,
                                                exercise_id:
                                                    operation.exercise_id,
                                                set_ids: deleteIds,
                                                sets: [],
                                                payload: null,
                                                created_at:
                                                    new Date().toISOString(),
                                            },
                                            operationKey(account, deletionId),
                                        );
                                    }
                                }

                                exercise.sets.sort(
                                    (a, b) => a.number - b.number,
                                );
                                workout.fingerprint =
                                    response.workout_fingerprint;

                                snapshots.put(snapshot, account);
                                operations.delete(key);
                                finish();
                            } catch (error) {
                                fail(error);
                            }
                        };
                    };
                },
            );
        },
    };

    globalThis.PTOfflineStore = Object.freeze(store);
})();