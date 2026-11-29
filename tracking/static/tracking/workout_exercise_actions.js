(() => {
    const list = document.querySelector("#workout-exercise-list");
    if (!list) return;

    function captureFields(row) {
        return [...row.querySelectorAll("input, textarea, select")]
            .filter(control => (
                control.name
                && !["hidden", "submit", "button"].includes(control.type)
            ))
            .map(control => ({
                name: control.name,
                value: control.value,
                checked: control.checked,
                type: control.type,
            }));
    }

    function restoreFields(row, saved) {
        const controls = [...row.querySelectorAll(
            "input, textarea, select"
        )];

        saved.forEach(item => {
            const control = controls.find(candidate => (
                candidate.name === item.name
                && candidate.type === item.type
                && (
                    !["checkbox", "radio"].includes(item.type)
                    || candidate.value === item.value
                )
            ));

            if (!control) return;

            if (["checkbox", "radio"].includes(item.type)) {
                control.checked = item.checked;
            } else {
                control.value = item.value;
            }
        });
    }

    list.addEventListener("submit", async event => {
        const form = event.target.closest("[data-inclusion-form]");
        if (!form) return;

        const button = event.submitter;
        const row = form.closest("[data-exercise-row]");
        const identifier = row?.querySelector(
            '[name="exercise_order"]'
        )?.value;

        if (!button || !row || !identifier) return;

        event.preventDefault();
        if (form.dataset.saving === "true") return;

        const data = new FormData(form);
        data.set(button.name, button.value);

        let feedback = form.querySelector("[data-action-feedback]");

        if (!feedback) {
            feedback = document.createElement("p");
            feedback.className = "muted";
            feedback.dataset.actionFeedback = "";
            feedback.setAttribute("role", "status");
            form.append(feedback);
        }

        form.dataset.saving = "true";
        form.setAttribute("aria-busy", "true");
        feedback.textContent = "Updating exercise…";

        const buttons = [...form.querySelectorAll("button")];
        buttons.forEach(control => {
            control.disabled = true;
        });

        try {
            const response = await fetch(form.action, {
                method: "POST",
                body: data,
                credentials: "same-origin",
            });

            const destination = new URL(response.url);

            if (
                !response.ok
                || destination.origin !== window.location.origin
                || destination.pathname !== window.location.pathname
            ) {
                throw new Error("Exercise could not be updated.");
            }

            const html = await response.text();
            const documentCopy = new DOMParser().parseFromString(
                html,
                "text/html"
            );

            const updated = [...documentCopy.querySelectorAll(
                "#workout-exercise-list [data-exercise-row]"
            )].find(candidate => (
                candidate.querySelector(
                    '[name="exercise_order"]'
                )?.value === identifier
            ));

            if (!updated) {
                throw new Error("Updated exercise was unavailable.");
            }

            // Capture immediately before replacement, so changes made
            // while the request was running are preserved too.
            const previousHeight = row.getBoundingClientRect().height;
            const savedFields = captureFields(row);
            const openDetails = [...row.querySelectorAll("details")]
                .map(details => details.open);
            const position = row.querySelector("[data-position]")?.textContent;
            const scroller = list.closest(".workout-order-scroll");
            const scrollTop = scroller?.scrollTop;
            const windowX = window.scrollX;
            const windowY = window.scrollY;
            const focusWasInside = row.contains(document.activeElement);

            const replacement = document.importNode(updated, true);
            replacement.dataset.orderRank = (
                row.dataset.orderRank || updated.dataset.orderRank
            );
            replacement.style.boxSizing = "border-box";
            replacement.style.minHeight = `${previousHeight}px`;
            restoreFields(replacement, savedFields);

            replacement.querySelectorAll("details").forEach((details, index) => {
                details.open = openDetails[index] ?? false;
            });

            // Preserve any local drag order, including an order
            // that is still being saved.
            const positionLabel = replacement.querySelector("[data-position]");
            if (positionLabel && position !== undefined) {
                positionLabel.textContent = position;
            }

            row.replaceWith(replacement);
            list.dispatchEvent(
                new Event("workout-inclusion-updated")
            );
            if (focusWasInside) {
                list.focus({ preventScroll: true });
            }
            const newForm = replacement.querySelector("[data-inclusion-form]");
            if (newForm) {
                const success = document.createElement("p");
                success.className = "muted";
                success.setAttribute("role", "status");
                success.textContent = "Exercise updated.";
                newForm.append(success);
            }
            const restoreScroll = () => {
                if (scroller) scroller.scrollTop = scrollTop;
                window.scrollTo(windowX, windowY);
            };

            restoreScroll();
            requestAnimationFrame(restoreScroll);
        } catch (error) {
            feedback.textContent =
                "Could not confirm the update. Your other entries are unchanged. Retry or refresh to check.";
        } finally {
            form.dataset.saving = "false";
            form.removeAttribute("aria-busy");
            buttons.forEach(control => {
                control.disabled = false;
            });
        }
    });
})();