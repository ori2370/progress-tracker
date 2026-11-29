(() => {
    const weights = document.querySelectorAll(
        'input[name="weight_kg"], input[name$="-weight_kg"]'
    );

    weights.forEach(weight => {
        const form = weight.closest("form");
        if (!form) return;

        const basisName = weight.name.replace(
            /weight_kg$/,
            "weight_basis"
        );
        const basis = form.elements.namedItem(basisName);
        if (!basis) return;

        const container = basis.closest(".form-field");
        if (!container) return;

        const update = () => {
            const isBodyweight = (
                weight.value.trim() !== ""
                && Number(weight.value) === 0
            );

            container.hidden = isBodyweight;
        };

        weight.addEventListener("input", update);
        weight.addEventListener("change", update);
        update();
    });
})();