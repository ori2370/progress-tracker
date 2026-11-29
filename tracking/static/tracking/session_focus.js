(() => {
    const toggle = document.querySelector('[name="new_focus"]');
    if (!toggle) return;

    const container = toggle.closest("details");

    const update = () => {
        container.querySelectorAll(
            '[name^="new-focus-"]'
        ).forEach(control => {
            control.disabled = !toggle.checked;
        });
    };

    toggle.addEventListener("change", update);
    update();
})();