(() => {
    const DATABASE = "progress-tracker-offline";
    const VERSION = 2;

    const openDatabase = () => new Promise((resolve, reject) => {
        const request = indexedDB.open(DATABASE, VERSION);

        request.onupgradeneeded = () => {
            const db = request.result;

            for (const name of ["snapshots", "meta", "operations"]) {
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

    const store = {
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
                    const snapshots = transaction.objectStore("snapshots");
                    const operations = transaction.objectStore("operations");
                    const activeRequest = meta.get("activeAccount");

                    activeRequest.onsuccess = () => {
                        if (activeRequest.result !== account) {
                            fail(new Error(
                                "Sign in to the downloaded account first.",
                            ));
                            return;
                        }

                        const snapshotRequest = snapshots.get(account);

                        snapshotRequest.onsuccess = () => {
                            try {
                                const { workout } = findExercise(
                                    snapshotRequest.result,
                                    exerciseId,
                                );

                                const sequenceRequest = meta.get(
                                    `sequence:${account}`,
                                );

                                sequenceRequest.onsuccess = () => {
                                    const sequence =
                                        (sequenceRequest.result || 0) + 1;

                                    const operation = {
                                        account_id: account,
                                        operation_id: crypto.randomUUID(),
                                        sequence,
                                        workout_id: workout.id,
                                        exercise_id: exerciseId,
                                        sets: structuredClone(sets),
                                        payload: null,
                                        created_at: new Date().toISOString(),
                                    };

                                    meta.put(
                                        sequence,
                                        `sequence:${account}`,
                                    );

                                    operations.add(
                                        operation,
                                        operationKey(
                                            account,
                                            operation.operation_id,
                                        ),
                                    );

                                    finish(operation);
                                };
                            } catch (error) {
                                fail(error);
                            }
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

                                    operation.payload = {
                                        action: "add_sets",
                                        operation_id: operation.operation_id,
                                        account_id: account,
                                        exercise_id: operation.exercise_id,
                                        base_fingerprint: workout.fingerprint,
                                        sets: operation.sets,
                                    };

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

                        // Another tab may already have acknowledged it.
                        if (!operation) {
                            finish();
                            return;
                        }

                        if (
                            response.operation_id !== operationId
                            || response.exercise_id !== operation.exercise_id
                            || response.workout_id !== operation.workout_id
                            || !Array.isArray(response.created_sets)
                            || !/^[a-f0-9]{64}$/.test(
                                response.workout_fingerprint || "",
                            )
                        ) {
                            fail(new Error("Unexpected sync response."));
                            return;
                        }

                        const snapshotRequest = snapshots.get(account);

                        snapshotRequest.onsuccess = () => {
                            try {
                                const snapshot = snapshotRequest.result;
                                const { workout, exercise } = findExercise(
                                    snapshot,
                                    operation.exercise_id,
                                );

                                const existingIds = new Set(
                                    exercise.sets.map(entry => entry.id),
                                );

                                for (const entry of response.created_sets) {
                                    if (!existingIds.has(entry.id)) {
                                        exercise.sets.push(entry);
                                        existingIds.add(entry.id);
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