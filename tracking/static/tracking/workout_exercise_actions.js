(() => {
    const list = document.getElementById("workout-exercise-list");
    const preparation = document.getElementById("workout-offline-status");
    if (!list || !preparation) return;

    const store = globalThis.PTOfflineStore;
    const accountId = preparation.dataset.accountId;

    list.addEventListener("submit", async event => {
        const form = event.target.closest("[data-inclusion-form]");
        if (!form) return;

        event.preventDefault();
        if (form.dataset.saving === "true") return;

        const button = event.submitter;
        const row = form.closest("[data-exercise-row]");
        const exerciseId = Number(
            row?.querySelector('[name="exercise_order"]')?.value,
        );

        if (!button || !Number.isSafeInteger(exerciseId) || exerciseId < 1) {
            return;
        }

        let feedback = form.querySelector("[data-action-feedback]");
        if (!feedback) {
            feedback = document.createElement("p");
            feedback.className = "muted";
            feedback.dataset.actionFeedback = "";
            feedback.setAttribute("role", "status");
            form.append(feedback);
        }

        const inclusion = button.value;
        const buttons = [...form.querySelectorAll("button")];
        form.dataset.saving = "true";
        form.setAttribute("aria-busy", "true");
        buttons.forEach(control => { control.disabled = true; });
        feedback.textContent = "Saving on this device…";

        try {
            await globalThis.PTWorkoutOfflineReady;
            await store.enqueueInclusion(accountId, exerciseId, inclusion);
            feedback.textContent = "Saved on this device — pending sync.";
            list.dispatchEvent(new Event("workout-inclusion-pending"));
        } catch (error) {
            feedback.textContent = `Change not saved. ${error.message}`;
        } finally {
            form.dataset.saving = "false";
            form.removeAttribute("aria-busy");
            buttons.forEach(control => { control.disabled = false; });
        }
    });
})();
