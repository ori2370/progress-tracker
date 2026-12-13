(() => {
    const root = document.getElementById("offline-workout-editor");
    if (!root) return;

    const store = globalThis.PTOfflineStore;
    const workoutRoute = location.pathname.match(
        /^\/gym\/workouts\/(\d+)\/$/,
    );
    let workoutId = workoutRoute ? Number(workoutRoute[1]) : null;
    let exerciseId = null;
    let rendering = 0;

    function element(tag, text, className) {
        const node = document.createElement(tag);
        if (text !== undefined) node.textContent = text;
        if (className) node.className = className;
        return node;
    }

    function button(text, action, secondary = false) {
        const node = element(
            "button",
            text,
            secondary ? "button secondary" : "button",
        );
        node.type = "button";
        node.addEventListener("click", action);
        return node;
    }

    function field(form, label, name, options = {}) {
        const wrapper = element("div", undefined, "form-field");
        const id = `offline-${name}`;
        const caption = element("label", label);
        caption.htmlFor = id;

        const input = document.createElement("input");
        input.id = id;
        input.name = name;
        input.type = "number";

        for (const [key, value] of Object.entries(options)) {
            input[key] = value;
        }

        wrapper.append(caption, input);
        form.append(wrapper);
        return input;
    }

    function describe(entry) {
        if (entry.duration_seconds != null) {
            const minutes = Math.floor(entry.duration_seconds / 60);
            const seconds = entry.duration_seconds % 60;
            return `${minutes} min ${seconds} sec`;
        }

        const basis = {
            total: "total",
            per_side: "per side",
            per_dumbbell: "per dumbbell",
        }[entry.weight_basis] || entry.weight_basis || "basis not recorded";

        return `${entry.reps} reps × ${entry.weight_kg} kg (${basis})`;
    }

    async function sync() {
        const status = document.getElementById("offline-workout-status");
        status.textContent = "Syncing pending entries…";

        try {
            const result = await PTOfflineSync.run();
            await render();
            status.textContent =
                `Sync complete. ${result.synced} pending save(s) acknowledged.`;
        } catch (error) {
            status.textContent =
                `${error.message} Entries saved locally remain on this device.`;
        }
    }

    async function render() {
        const revision = ++rendering;
        const snapshot = await store.getActiveSnapshot();
        const pending = snapshot
            ? await store.listOperations(snapshot.account.id)
            : [];

        if (revision !== rendering) return;

        root.replaceChildren();

        if (!snapshot) {
            root.append(element(
                "p",
                "Download your workout data to make active workouts available here.",
                "muted",
            ));
            return;
        }

        const workouts = snapshot.active_workouts;
        const selected = workouts.find(entry => entry.id === workoutId);

        if (!selected) {
            root.append(element("h2", "Active workouts"));

            for (const workout of workouts) {
                const card = element("article", undefined, "card");
                card.append(
                    element("h3", workout.title),
                    element("p", workout.date, "muted"),
                    button("Open workout", () => {
                        workoutId = workout.id;
                        exerciseId = null;
                        render().catch(showError);
                    }),
                );
                root.append(card);
            }

            if (!workouts.length) {
                root.append(element(
                    "p",
                    "No active workouts were included in the download.",
                ));
            }

            return;
        }

        root.append(
            button("Back to active workouts", () => {
                workoutId = null;
                exerciseId = null;
                render().catch(showError);
            }, true),
            element("h2", selected.title),
        );

        const selectedExercise = selected.exercises.find(
            entry => entry.id === exerciseId,
        );

        if (!selectedExercise) {
            for (const exercise of selected.exercises) {
                if (exercise.inclusion !== "included") continue;

                const localRows = pending
                    .filter(entry => entry.exercise_id === exercise.id)
                    .flatMap(entry => entry.sets);

                const card = element("article", undefined, "card");
                card.append(
                    element("h3", exercise.name),
                    element(
                        "p",
                        `${exercise.sets.length} saved on server · `
                        + `${localRows.length} pending`,
                        "muted",
                    ),
                    button("Log exercise", () => {
                        exerciseId = exercise.id;
                        render().catch(showError);
                    }),
                );

                if (exercise.notes) {
                    card.append(element("p", exercise.notes));
                }

                root.append(card);
            }

            return;
        }

        const exercise = selectedExercise;

        root.append(
            button("Back to workout", () => {
                exerciseId = null;
                render().catch(showError);
            }, true),
            element("h3", exercise.name),
        );

        const recorded = element("section", undefined, "card");
        recorded.append(element("h4", "Recorded entries"));

        for (const entry of exercise.sets) {
            recorded.append(element(
                "p",
                `${entry.set_type === "warmup" ? "Warm-up" : "Working"}: `
                + describe(entry),
            ));
        }

        const localRows = pending
            .filter(entry => entry.exercise_id === exercise.id)
            .flatMap(entry => entry.sets);

        for (const entry of localRows) {
            recorded.append(element(
                "p",
                `${describe(entry)} — Saved on this device; pending sync`,
            ));
        }

        if (!exercise.sets.length && !localRows.length) {
            recorded.append(element("p", "No entries recorded yet."));
        }

        root.append(recorded);

        const form = element("form", undefined, "card");
        const timed = exercise.tracking_mode === "duration";
        let setType;

        if (!exercise.duration_only) {
            const wrapper = element("div", undefined, "form-field");
            const label = element("label", "Set type");
            label.htmlFor = "offline-set-type";

            setType = document.createElement("select");
            setType.id = "offline-set-type";

            for (const [value, text] of [
                ["working", "Working set"],
                ["warmup", "Warm-up"],
            ]) {
                const option = element("option", text);
                option.value = value;
                setType.append(option);
            }

            wrapper.append(label, setType);
            form.append(wrapper);
        }

        let reps;
        let weight;
        let basis;
        let minutes;
        let seconds;

        if (timed) {
            minutes = field(form, "Minutes", "minutes", {
                min: "0",
                max: "35791394",
                step: "1",
                value: "0",
                required: true,
            });

            seconds = field(form, "Seconds", "seconds", {
                min: "0",
                max: "59",
                step: "1",
                value: "0",
                required: true,
            });
        } else {
            reps = field(form, "Reps", "reps", {
                min: "1",
                max: "32767",
                step: "1",
                required: true,
            });

            weight = field(form, "Weight (kg)", "weight", {
                min: "0",
                max: "9999.99",
                step: "0.01",
                required: true,
            });

            const wrapper = element("div", undefined, "form-field");
            const label = element("label", "Weight basis");
            label.htmlFor = "offline-weight-basis";

            basis = document.createElement("select");
            basis.id = "offline-weight-basis";

            for (const [value, text] of [
                ["total", "Total"],
                ["per_side", "Per side"],
                ["per_dumbbell", "Per dumbbell"],
            ]) {
                const option = element("option", text);
                option.value = value;
                basis.append(option);
            }

            wrapper.append(label, basis);
            form.append(wrapper);
        }

        const feedback = element("p");
        feedback.setAttribute("role", "status");

        const save = element("button", "Save on this device", "button");
        save.type = "submit";
        form.append(feedback, save);

        form.addEventListener("submit", async event => {
            event.preventDefault();
            if (!form.reportValidity()) return;

            const duration = timed
                ? Number(minutes.value) * 60 + Number(seconds.value)
                : null;

            if (timed && (!Number.isSafeInteger(duration) || duration < 1)) {
                feedback.textContent = "Enter a duration greater than zero.";
                return;
            }

            const entry = {
                set_type: setType?.value || "working",
                reps: timed ? null : Number(reps.value),
                weight_kg: timed ? null : weight.value,
                weight_basis: timed ? "" : basis.value,
                duration_seconds: duration,
            };

            save.disabled = true;

            try {
                await store.enqueueSets(
                    snapshot.account.id,
                    exercise.id,
                    [entry],
                );

                await render();

                document.getElementById("offline-workout-status").textContent =
                    "Saved on this device — pending sync.";
            } catch (error) {
                feedback.textContent = error.message;
                save.disabled = false;
            }
        });

        root.append(form);
    }

    function showError(error) {
        document.getElementById("offline-workout-status").textContent =
            error.message;
    }

    document.getElementById("offline-sync-now")
        .addEventListener("click", sync);

    window.addEventListener("pt-offline-data-ready", () => {
        render().catch(showError);
    });

    navigator.serviceWorker?.addEventListener("message", event => {
        if (event.data?.type === "offline-account-locked") {
            workoutId = null;
            exerciseId = null;
            root.replaceChildren();
        }
    });

    render().catch(showError);
})();