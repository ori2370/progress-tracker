(() => {
    const editor = document.querySelector("#workout-sets-editor");
    if (!editor) return;

    const rows = [...editor.querySelectorAll(".workout-set-row")];
    const recorded = editor.querySelector("#last-recorded-set");
    const explicitBasis = new Set();

    const field = (row, name) => (
        row.querySelector(`[name$="-${name}"]`)
    );

    function readRow(row) {
        return {
            reps: field(row, "reps")?.value ?? "",
            weight: field(row, "weight_kg")?.value ?? "",
            basis: field(row, "weight_basis")?.value ?? "",
            minutes: field(row, "minutes")?.value ?? "",
            seconds: field(row, "seconds")?.value ?? "",
        };
    }

    function readRecorded() {
        if (!recorded) return null;

        const duration = recorded.dataset.duration ?? "";
        const total = duration === "" ? null : Number(duration);

        return {
            reps: recorded.dataset.reps ?? "",
            weight: recorded.dataset.weight ?? "",
            basis: recorded.dataset.basis ?? "",
            minutes: total === null ? "" : String(Math.floor(total / 60)),
            seconds: total === null ? "" : String(total % 60),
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
        return index > 0
            ? readRow(rows[index - 1])
            : readRecorded();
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
            const suggestion = row.querySelector("[data-weight-suggestion]");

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
                    copy.textContent = `Previous set: ${describe(previous, timed)}`;
                }
            }

            if (suggestion) {
                suggestion.hidden = values.weight !== "";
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
        row.addEventListener("input", updateControls);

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

        row.querySelector("[data-weight-suggestion]")?.addEventListener(
            "click",
            event => {
                const button = event.currentTarget;

                setValue(row, "weight_kg", button.dataset.weight);
                setValue(row, "weight_basis", button.dataset.basis);
                explicitBasis.add(row);
                inheritBasis(index, button.dataset.basis);

                row.querySelector("[data-copy-feedback]").textContent =
                    "Last workout's weight selected. Reps are unchanged.";

                updateControls();
            }
        );
    });

    updateControls();
})();