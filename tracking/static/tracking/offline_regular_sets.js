(() => {
    const panel = document.getElementById("regular-offline-entries");
    if (!panel) return;

    const editor = document.getElementById("workout-sets-editor");
    const status = document.getElementById("regular-offline-status");
    const list = document.getElementById("regular-offline-list");
    const syncButton = document.getElementById("regular-offline-sync");
    const store = globalThis.PTOfflineStore;
    const accountId = panel.dataset.accountId;
    const exerciseId = Number(panel.dataset.exerciseId);

    let saving = false;
    let syncing = false;
    let syncBlocked = false;
    let extraRequested = editor?.dataset.extraRequested === "true";

    const extraButton = document.createElement("button");
    extraButton.type = "button";
    extraButton.className = "button secondary";
    extraButton.textContent = "Log another set";
    extraButton.hidden = true;

    extraButton.addEventListener("click", () => {
        extraRequested = true;
        refreshPending().catch(error => {
            status.textContent = error.message;
        });
    });

    editor?.after(extraButton);

    async function updateRemainingRows(pendingEntries) {
        if (!editor || hasEnteredValues()) return;
        if (editor.dataset.durationOnly === "true") return;

        const snapshot = await store.getSnapshot(accountId);
        let savedExercise;

        for (const workout of snapshot?.active_workouts || []) {
            savedExercise = workout.exercises.find(
                exercise => exercise.id === exerciseId,
            );
            if (savedExercise) break;
        }

        const operations = await store.listOperations(accountId);
        const deletedIds = new Set(
            operations
                .filter(operation =>
                    operation.exercise_id === exerciseId
                    && operation.kind === "delete_sets",
                )
                .flatMap(operation => operation.set_ids),
        );

        const serverWorkingCount = savedExercise
            ? savedExercise.sets.filter(entry =>
                entry.set_type === "working"
                && !deletedIds.has(entry.id),
            ).length
            : Number(editor.dataset.workingCount || 0);

        const pendingWorkingCount = pendingEntries.filter(
            entry => entry.set_type === "working",
        ).length;

        const completed = serverWorkingCount + pendingWorkingCount;
        const planned = Number(editor.dataset.plannedSets);
        const remaining = Math.max(0, planned - completed);

        const heading = document.getElementById("recorded-sets-heading");

        if (heading) {
            heading.textContent = completed >= planned
                ? `✓ All ${planned} planned sets recorded`
                : `${completed} of ${planned} working sets recorded`;
        }
        const visibleCount = extraRequested ? 1 : remaining;
        const rows = [...editor.querySelectorAll(".workout-set-row")];

        rows.forEach((row, index) => {
            const visible = index < visibleCount;
            row.hidden = !visible;

            row.querySelectorAll("input, select, textarea, button")
                .forEach(control => {
                    control.disabled = !visible;
                });

            const legend = row.querySelector("legend");
            if (legend) legend.textContent = `Set ${completed + index + 1}`;
        });

        const submit = editor.querySelector('button[type="submit"]');
        if (submit) submit.hidden = visibleCount === 0;

        extraButton.hidden = remaining > 0 || extraRequested;
    }
    const field = (row, name) =>
        row.querySelector(`[name$="-${name}"]`);

    const value = (row, name) =>
        field(row, name)?.value.trim() || "";

    function hasEnteredValues() {
        return [...(editor?.querySelectorAll(".workout-set-row") || [])]
            .some(row => [
                "reps",
                "weight_kg",
                "minutes",
                "seconds",
            ].some(name => value(row, name) !== ""));
    }

    function readEntries() {
        const entries = [];
        const rows = editor.querySelectorAll(".workout-set-row");

        for (const row of rows) {
            if (row.hidden) continue;
            const reps = value(row, "reps");
            const weight = value(row, "weight_kg");
            const minutes = value(row, "minutes");
            const seconds = value(row, "seconds");

            if (![reps, weight, minutes, seconds].some(Boolean)) continue;

            const timed = Boolean(field(row, "minutes"));
            const setType = value(row, "set_type") || "working";

            if (timed) {
                const duration =
                    Number(minutes || 0) * 60 + Number(seconds || 0);

                if (
                    !Number.isInteger(Number(minutes || 0))
                    || !Number.isInteger(Number(seconds || 0))
                    || Number(minutes || 0) < 0
                    || Number(seconds || 0) < 0
                    || Number(seconds || 0) > 59
                    || !Number.isSafeInteger(duration)
                    || duration < 1
                    || duration > 2147483647
                ) {
                    throw new Error(
                        "Enter a positive duration with seconds from 0 to 59.",
                    );
                }

                entries.push({
                    set_type: setType,
                    reps: null,
                    weight_kg: null,
                    weight_basis: "",
                    duration_seconds: duration,
                });
            } else {
                if (
                    reps === ""
                    || !Number.isInteger(Number(reps))
                    || Number(reps) < 1
                    || Number(reps) > 32767
                ) {
                    throw new Error("Enter valid reps for every filled set.");
                }

                if (
                    !/^\d+(?:\.\d{1,2})?$/.test(weight)
                    || Number(weight) > 9999.99
                ) {
                    throw new Error(
                        "Enter a weight for every filled set. "
                        + "Use 0 for bodyweight.",
                    );
                }

                entries.push({
                    set_type: setType,
                    reps: Number(reps),
                    weight_kg: weight,
                    weight_basis: value(row, "weight_basis"),
                    duration_seconds: null,
                });
            }
        }

        if (!entries.length) {
            throw new Error("Fill at least one set or duration before saving.");
        }

        return entries;
    }

    async function refreshPending() {
        const operations = await store.listOperations(accountId);
        const snapshot = await store.getSnapshot(accountId);
        const savedExercise = snapshot?.active_workouts
            .flatMap(workout => workout.exercises)
            .find(exercise => exercise.id === exerciseId);

        const deletedIds = new Set(
            operations
                .filter(operation =>
                    operation.exercise_id === exerciseId
                    && operation.kind === "delete_sets",
                )
                .flatMap(operation => operation.set_ids),
        );

        const savedIds = new Set(
            (savedExercise?.sets || []).map(entry => entry.id),
        );

        document.querySelectorAll("[data-recorded-set-id]")
            .forEach(row => {
                const id = Number(row.dataset.recordedSetId);

                row.hidden = deletedIds.has(id)
                    || (Boolean(savedExercise) && !savedIds.has(id));
            });
        const entries = operations
            .filter(operation => operation.exercise_id === exerciseId)
            .flatMap(operation =>
                operation.sets.map((entry, index) => ({
                    ...entry,
                    operationId: operation.operation_id,
                    entryIndex: index,
                    cancelled: (
                        operation.cancelled_indices || []
                    ).includes(index),
                })),
            )
            .filter(entry => !entry.cancelled);

        list.replaceChildren();

        for (const entry of entries) {
            const item = document.createElement("li");

            const description = entry.duration_seconds != null
                ? `${Math.floor(entry.duration_seconds / 60)} min `
                    + `${entry.duration_seconds % 60} sec`
                : `${entry.reps} reps × ${entry.weight_kg} kg`;

            const type = entry.set_type === "warmup" ? "Warm-up" : "Working";

            item.textContent =
                `${type}: ${description} — pending sync`;
            const remove = document.createElement("button");
            remove.type = "button";
            remove.className = "button secondary";
            remove.textContent = "Delete";

            remove.addEventListener("click", async () => {
                remove.disabled = true;

                try {
                    await store.cancelPendingEntry(
                        accountId,
                        entry.operationId,
                        entry.entryIndex,
                    );

                    await refreshPending();

                    status.textContent =
                        "Entry removed locally. "
                        + "Any required server deletion is pending sync.";

                    syncPending();
                } catch (error) {
                    status.textContent = error.message;
                    remove.disabled = false;
                }
            });

            item.append(document.createTextNode(" "), remove);
            list.append(item);
        }
        await updateRemainingRows(entries);
        return operations.length;
    }

    async function syncPending() {
        if (saving || syncing || syncBlocked) return;

        syncing = true;
        syncButton.disabled = true;
        let retryPending = false;

        try {
            const count = await refreshPending();
            if (!count) return;

            panel.hidden = false;
            status.textContent = "Syncing entries saved on this device…";

            const result = await PTOfflineSync.run();
            const remaining = await refreshPending();

            if (remaining) {
                status.textContent = "Saved on this device — pending sync.";
                retryPending = true;
            } else {
                status.textContent = "Entries saved on the server.";

                // Never reload while another local save or entry is underway.
                if (
                    result.synced
                    && !saving
                    && !hasEnteredValues()
                ) {
                    location.reload();
                }
            }
        } catch (error) {
            syncBlocked = error.pauseSync === true;
            panel.hidden = false;
            status.textContent =
                `Pending entries remain saved on this device. ${error.message}`;
        } finally {
            syncing = false;
            syncButton.disabled = false;

            if (retryPending) {
                setTimeout(syncPending, 0);
            }
        }
    }

    editor?.addEventListener("submit", async event => {
        event.preventDefault();

        if (saving) return;
        if (!editor.reportValidity()) return;

        panel.hidden = false;
        let queued = false;
        const submit = editor.querySelector('button[type="submit"]');

        try {
            const entries = readEntries();

            saving = true;
            if (submit) submit.disabled = true;
            status.textContent = "Preparing to save on this device…";

            await globalThis.PTWorkoutOfflineReady;

            const snapshot = await store.getActiveSnapshot();

            if (String(snapshot?.account.id) !== accountId) {
                throw new Error(
                    "Offline data for this account is unavailable. "
                    + "Your filled fields have been kept.",
                );
            }

            await store.enqueueSets(accountId, exerciseId, entries);
            queued = true;
            extraRequested = false;

            // Clear only after IndexedDB confirms the save.
            for (const row of editor.querySelectorAll(".workout-set-row")) {
                for (const name of [
                    "reps",
                    "weight_kg",
                    "minutes",
                    "seconds",
                ]) {
                    const input = field(row, name);
                    if (input) input.value = "";
                }

                row.dispatchEvent(new Event("input", { bubbles: true }));
            }

            status.textContent = "Saved on this device — pending sync.";
            await refreshPending();
        } catch (error) {
            status.textContent = queued
                ? `Saved on this device — pending sync. ${error.message}`
                : `Not saved. ${error.message}`;
        } finally {
            saving = false;
            if (submit) submit.disabled = false;
        }

        if (queued) await syncPending();
    });
    document.addEventListener("click", async event => {
        const link = event.target.closest("a[data-offline-delete]");
        if (!link) return;

        const row = link.closest("[data-recorded-set-id]");
        if (!row) return;

        event.preventDefault();

        if (link.dataset.deleting === "true") return;
        link.dataset.deleting = "true";
        panel.hidden = false;

        try {
            await globalThis.PTWorkoutOfflineReady;

            await store.enqueueSetDeletion(
                accountId,
                exerciseId,
                Number(row.dataset.recordedSetId),
            );

            await refreshPending();
            status.textContent =
                "Deletion saved on this device — pending sync.";

            syncPending();
        } catch (error) {
            status.textContent = `Deletion not saved. ${error.message}`;
        } finally {
            delete link.dataset.deleting;
        }
    });
    syncButton.addEventListener("click", () => {
        syncBlocked = false;
        syncPending();
    });

    setInterval(() => {
        if (document.visibilityState === "visible") {
            syncPending();
        }
    }, 15000);

    document.addEventListener("visibilitychange", () => {
        if (document.visibilityState === "visible") {
            syncPending();
        }
    });

    window.addEventListener("online", syncPending);
    window.addEventListener("focus", syncPending);

    globalThis.PTWorkoutOfflineReady?.then(async () => {
        const count = await refreshPending();

        if (count) {
            panel.hidden = false;
            status.textContent = "Saved on this device — pending sync.";
        }

        await syncPending();
    }).catch(error => {
        panel.hidden = false;
        status.textContent = error.message;
    });
})();