(() => {
    const editor = document.querySelector("#workout-sets-editor");
    if (!editor) return;

    const rows = [...editor.querySelectorAll(".workout-set-row")];
    const explicitBasis = new Set();
    const previousWeights = JSON.parse(
        document.querySelector("#previous-working-weights")?.textContent
        || "{}"
    );
    const latestSetsByType = JSON.parse(
        document.querySelector("#latest-sets-by-type")?.textContent
        || "{}"
    );
    const field = (row, name) => (
        row.querySelector(`[name$="-${name}"]`)
    );

    function readRow(row) {
        return {
            setType: field(row, "set_type")?.value || "working",
            reps: field(row, "reps")?.value ?? "",
            weight: field(row, "weight_kg")?.value ?? "",
            basis: field(row, "weight_basis")?.value ?? "",
            minutes: field(row, "minutes")?.value ?? "",
            seconds: field(row, "seconds")?.value ?? "",
        };
    }


    function hasValues(values) {
        return values && [
            values.reps,
            values.weight,
            values.minutes,
            values.seconds,
        ].some(value => value !== "");
    }

    function isComplete(values, timed) {
        if (!values) return false;

        if (timed) {
            return (
                Number(values.minutes || 0) * 60
                + Number(values.seconds || 0)
            ) > 0;
        }

        return values.reps !== "" && values.weight !== "";
    }

    function describe(values, timed) {
        if (timed) {
            const minutes = Number(values.minutes || 0);
            const seconds = Number(values.seconds || 0);

            return [
                minutes ? `${minutes} min` : "",
                seconds ? `${seconds} sec` : "",
            ].filter(Boolean).join(" ");
        }

        if (Number(values.weight) === 0) {
            return `${values.reps} reps · Bodyweight`;
        }

        const basisLabels = {
            total: "total",
            per_side: "per side",
            dumbbell: "per dumbbell",
        };

        const basis = basisLabels[values.basis] ?? "basis not recorded";

        return `${values.reps} reps · ${values.weight} kg ${basis}`;
    }

    function previousValues(index) {
        const row = rows[index];
        const setType = field(row, "set_type")?.value || "working";
        const timed = Boolean(field(row, "minutes"));

        for (let previousIndex = index - 1; previousIndex >= 0; previousIndex--) {
            const values = readRow(rows[previousIndex]);

            if (
                values.setType === setType
                && isComplete(values, timed)
            ) {
                return values;
            }
        }

        return latestSetsByType[setType] || null;
    }

    function inheritBasis(index, basis) {
        if (!basis) return;

        rows.slice(index + 1).forEach(row => {
            const select = field(row, "weight_basis");

            if (
                select
                && !explicitBasis.has(row)
                && !hasValues(readRow(row))
            ) {
                select.value = basis;
            }
        });
    }

    function updateControls() {

        rows.forEach((row, index) => {
            const values = readRow(row);
            const timed = Boolean(field(row, "minutes"));
            const previous = previousValues(index);
            const copy = row.querySelector("[data-copy-previous]");
            const suggestions = row.querySelector("[data-weight-suggestions]");
            const isWorking = (
                (field(row, "set_type")?.value || "working") === "working"
            );

            if (copy) {
                const available = (
                    isComplete(previous, timed)
                    && (
                        timed
                        || Number(previous.weight) === 0
                        || Boolean(previous.basis)
                    )
                );

                copy.hidden = !available || isComplete(values, timed);

                if (available) {
                    const label = editor.dataset.durationOnly === "true"
                        ? "Previous duration"
                        : isWorking
                            ? "Previous working set"
                            : "Previous warm-up";

                    copy.textContent =
                        `${label}: ${describe(previous, timed)}`;
                }
            }

            if (suggestions) {
                suggestions.hidden = (
                    !isWorking
                    || values.weight !== ""
                    || !suggestions.querySelector("[data-weight-suggestion]")
                );
            }
        });
    }

    function setValue(row, name, value) {
        const input = field(row, name);
        if (!input) return;

        input.value = value;
        input.dispatchEvent(new Event("input", { bubbles: true }));
    }

    rows.forEach((row, index) => {
        const suggestions = row.querySelector("[data-weight-suggestions]");

        if (suggestions) {
            Object.values(previousWeights).forEach(match => {
                const button = document.createElement("button");
                button.type = "button";
                button.className = "weight-suggestion";
                button.dataset.weightSuggestion = "";
                button.dataset.weight = match.weight;
                button.dataset.basis = match.basis;
                button.textContent =
                    `${match.display} (${match.reps} reps)`;
                button.setAttribute(
                    "aria-label",
                    `Last workout: ${match.display} (${match.reps} reps)`
                );
                suggestions.querySelector("[data-weight-options]").append(button);
            });
        }

        row.addEventListener("input", updateControls);
        row.addEventListener("change", updateControls);
        const basis = field(row, "weight_basis");

        basis?.addEventListener("change", () => {
            explicitBasis.add(row);
            inheritBasis(index, basis.value);
            updateControls();
        });

        row.querySelector("[data-copy-previous]")?.addEventListener(
            "click",
            () => {
                const values = previousValues(index);
                const timed = Boolean(field(row, "minutes"));

                if (!isComplete(values, timed)) return;

                if (timed) {
                    setValue(row, "minutes", values.minutes);
                    setValue(row, "seconds", values.seconds);
                } else {
                    setValue(row, "reps", values.reps);
                    setValue(row, "weight_kg", values.weight);

                    if (values.basis) {
                        setValue(row, "weight_basis", values.basis);
                        explicitBasis.add(row);
                        inheritBasis(index, values.basis);
                    }
                }

                row.querySelector("[data-copy-feedback]").textContent =
                    "Previous set copied. Not saved yet.";

                updateControls();
            }
        );

        suggestions?.addEventListener("click", event => {
            const button = event.target.closest(
                "button[data-weight-suggestion]"
            );

            if (!button || !suggestions.contains(button)) return;
            if (!button.dataset.weight || !button.dataset.basis) return;

            setValue(row, "weight_kg", button.dataset.weight);
            setValue(row, "weight_basis", button.dataset.basis);
            explicitBasis.add(row);
            inheritBasis(index, button.dataset.basis);

            row.querySelector("[data-copy-feedback]").textContent =
                "Last workout's weight selected. Reps are unchanged.";

            updateControls();
        });
    });

    updateControls();
})();