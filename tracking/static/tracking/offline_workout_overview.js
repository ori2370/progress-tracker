(() => {
    const container = document.getElementById("workout-exercise-list");
    const preparationStatus = document.getElementById("workout-offline-status");

    if (!container || !preparationStatus) return;

    const store = globalThis.PTOfflineStore;
    const accountId = preparationStatus.dataset.accountId;
    const workoutId = Number(preparationStatus.dataset.workoutId);

    const status = document.createElement("p");
    status.className = "muted";
    status.setAttribute("role", "status");
    status.setAttribute("aria-live", "polite");
    preparationStatus.after(status);

    const retry = document.createElement("button");
    retry.type = "button";
    retry.className = "button secondary";
    retry.textContent = "Retry sync";
    retry.hidden = true;
    status.after(retry);

    let running = false;
    let blocked = false;

    function durationDisplay(seconds) {
        const minutes = Math.floor(seconds / 60);
        return `${minutes} min ${seconds % 60} sec`;
    }
    function updateRecordedContent(card, exercise, entries, progress) {
        let details = card.querySelector(".workout-set-details");

        if (!details && entries.length) {
            details = document.createElement("details");
            details.className = "workout-set-details";

            const summary = document.createElement("summary");
            summary.textContent = exercise.duration_only
                ? "View recorded durations"
                : "View recorded sets";

            const list = document.createElement("div");
            list.className = "recorded-set-list";

            details.append(summary, list);
            progress.after(details);
        }

        if (details) {
            details.hidden = entries.length === 0
                || exercise.inclusion !== "included";

            const signature = JSON.stringify(entries);

            if (details.dataset.localEntries !== signature) {
                let list = details.querySelector(".recorded-set-list");

                if (!list) {
                    list = document.createElement("div");
                    list.className = "recorded-set-list";
                    details.append(list);
                }

                list.replaceChildren();

                entries.forEach((entry, index) => {
                    const line = document.createElement("div");
                    line.className = "recorded-set-line";

                    const label = document.createElement("strong");
                    label.textContent = exercise.duration_only
                        ? `Duration ${index + 1}`
                        : entry.set_type === "warmup"
                            ? "Warm-up"
                            : `Set ${index + 1}`;

                    const result = document.createElement("span");

                    if (entry.duration_seconds != null) {
                        result.textContent = durationDisplay(
                            entry.duration_seconds,
                        );
                    } else {
                        const basis = {
                            total: "total",
                            per_side: "per side",
                            dumbbell: "per dumbbell",
                        }[entry.weight_basis] || "basis not recorded";

                        result.textContent = Number(entry.weight_kg) === 0
                            ? `${entry.reps} reps · Bodyweight`
                            : `${entry.reps} reps · `
                                + `${entry.weight_kg} kg (${basis})`;
                    }

                    line.append(label, result);

                    if (entry.pending) {
                        const notice = document.createElement("span");
                        notice.className = "muted";
                        notice.textContent = "Pending sync";
                        line.append(notice);
                    } else {
                        const edit = document.createElement("a");
                        edit.href = `/gym/sets/${entry.id}/edit/`;
                        edit.textContent = "Edit";

                        const remove = document.createElement("a");
                        remove.href = `/gym/sets/${entry.id}/delete/`;
                        remove.textContent = "Delete";

                        line.append(edit, remove);
                    }

                    list.append(line);
                });

                details.dataset.localEntries = signature;
            }
        }

        const logPath = `/gym/workout-exercises/${exercise.id}/sets/log/`;
        let log = card.querySelector(`a[href="${logPath}"]`);

        if (!log && exercise.inclusion === "included") {
            const group = document.createElement("div");
            group.className = "form-actions";
            log = document.createElement("a");
            log.className = "button";
            log.href = logPath;
            log.textContent = exercise.tracking_mode === "duration"
                ? "Log duration"
                : "Log sets";
            group.append(log);
            card.append(group);
        }

        if (log) {
            const group = log.closest(".form-actions");
            if (group) group.hidden = exercise.inclusion !== "included";
        }

        let actions = card.querySelector("[data-inclusion-form]");

        if (!actions && !entries.length) {
            actions = document.createElement("form");
            actions.method = "post";
            actions.action =
                `/gym/workout-exercises/${exercise.id}/inclusion/`;
            actions.dataset.inclusionForm = "";

            const csrf = document.querySelector(
                '#workout-order-form [name="csrfmiddlewaretoken"]',
            );
            if (csrf) actions.append(csrf.cloneNode(true));
            card.append(actions);
        }

        if (actions) {
            actions.hidden = entries.length > 0;
            let buttons = actions.querySelector(".form-actions");

            if (!buttons) {
                buttons = document.createElement("div");
                buttons.className = "form-actions";
                actions.prepend(buttons);
            }

            if (buttons.dataset.localInclusion !== exercise.inclusion) {
                const choices = exercise.inclusion === "included"
                    ? [
                        ["omitted", "Not doing today"],
                        ["skipped", "Skip exercise"],
                    ]
                    : [["included", "Restore exercise"]];

                buttons.replaceChildren();
                for (const [value, text] of choices) {
                    const button = document.createElement("button");
                    button.type = "submit";
                    button.className = "button secondary";
                    button.name = "inclusion";
                    button.value = value;
                    button.textContent = text;
                    buttons.append(button);
                }
                buttons.dataset.localInclusion = exercise.inclusion;
            }
        }
    }

    async function renderProgress() {
        const snapshot = await store.getActiveSnapshot();

        if (String(snapshot?.account.id) !== accountId) return null;

        const workout = snapshot.active_workouts.find(
            entry => entry.id === workoutId,
        );
        if (!workout) return null;

        const operations = await store.listOperations(accountId);
        let recordedExercises = 0;
        let workingTotal = 0;

        for (const exercise of workout.exercises) {
            const projected = store.projectExercise(exercise, operations);
            const entries = projected.sets;
            const inclusion = projected.inclusion;

            const workingCount = exercise.duration_only
                ? 0
                : entries.filter(
                    entry => entry.set_type === "working",
                ).length;

            const warmupCount = exercise.duration_only
                ? 0
                : entries.filter(
                    entry => entry.set_type === "warmup",
                ).length;

            if (inclusion === "included") {
                if (entries.length) recordedExercises += 1;
                workingTotal += workingCount;
            }

            const card = [...container.querySelectorAll(
                "[data-exercise-row]",
            )].find(node =>
                Number(
                    node.querySelector('[name="exercise_order"]')?.value,
                ) === exercise.id,
            );

            if (!card) continue;
            card.dataset.inclusion = inclusion;

            // Replace the original server-only skipped/omitted message.
            for (const child of card.children) {
                if (
                    child.tagName === "P"
                    && !child.hasAttribute("data-local-recording-summary")
                    && (
                        child.textContent.trim() === "Skipped"
                        || child.textContent.trim().startsWith("Not doing today")
                    )
                ) {
                    child.hidden = true;
                }
            }

            card.querySelectorAll("[data-server-recording-summary]")
                .forEach(node => {
                    node.hidden = true;
                });

            let summary = card.querySelector("[data-local-recording-summary]");

            if (!summary) {
                summary = document.createElement("p");
                summary.dataset.localRecordingSummary = "";
                card.querySelector("h2").after(summary);
            }

            if (inclusion !== "included") {
                summary.textContent = inclusion === "skipped"
                    ? "Skipped"
                    : "Not doing today · Hidden from the completed workout.";
                card.dataset.complete = "false";
            } else if (exercise.duration_only) {
                const seconds = entries.reduce(
                    (total, entry) => total + (entry.duration_seconds || 0),
                    0,
                );

                summary.textContent =
                    `${durationDisplay(seconds)} recorded`;

                card.dataset.complete = String(entries.length > 0);
            } else {
                summary.textContent =
                    `${workingCount}/${exercise.planned_sets} `
                    + "working sets recorded";

                if (warmupCount) {
                    summary.append(document.createTextNode(
                        ` · ${warmupCount} warm-up(s)`,
                    ));
                }

                card.dataset.complete = String(
                    workingCount >= exercise.planned_sets,
                );
            }

            if (projected.hasPending) {
                const notice = document.createElement("span");
                notice.className = "muted";
                notice.textContent = " · Pending sync";
                notice.title =
                    "These changes are saved on this device "
                    + "and have not all been acknowledged by the server.";

                summary.append(notice);
            }
            updateRecordedContent(
                card,
                { ...exercise, inclusion },
                entries,
                summary,
            );
        }
        container.dispatchEvent(new Event("workout-progress-updated"));
        const exerciseTotal = document.querySelector(
            '[data-offline-total="exercises"]',
        );
        const workingSetsTotal = document.querySelector(
            '[data-offline-total="working"]',
        );

        if (exerciseTotal) {
            exerciseTotal.textContent = String(recordedExercises);
        }

        if (workingSetsTotal) {
            workingSetsTotal.textContent = String(workingTotal);
        }

        return operations.length;
    }

    async function tick() {
        if (running) return;
        running = true;

        try {
            const count = await renderProgress();

            if (count === null) return;

            if (!count) {
                status.textContent = "All logged entries are synced.";
                return;
            }

            status.textContent =
                "Changes saved on this device — pending sync.";

            if (blocked) return;

            await PTOfflineSync.run();
            const remaining = await renderProgress();

            status.textContent = remaining
                ? "Changes saved on this device — pending sync."
                : "All logged entries are synced.";

            retry.hidden = true;
        } catch (error) {
            blocked = error.pauseSync === true;
            status.textContent =
                `Changes remain saved on this device. ${error.message}`;
            retry.hidden = false;
        } finally {
            running = false;
        }
    }

    container.addEventListener("workout-inclusion-pending", () => {
        // Render the saved local change even if a network sync is in progress.
        renderProgress().then(() => tick()).catch(error => {
            status.textContent = error.message;
        });
    });

    retry.addEventListener("click", () => {
        blocked = false;
        tick();
    });

    setInterval(() => {
        if (document.visibilityState === "visible") tick();
    }, 15000);

    window.addEventListener("online", tick);
    window.addEventListener("focus", tick);

    document.addEventListener("visibilitychange", () => {
        if (document.visibilityState === "visible") tick();
    });

    globalThis.PTWorkoutOfflineReady?.then(tick);
    globalThis.PTWorkoutOfflinePrepared?.then(tick);
})();