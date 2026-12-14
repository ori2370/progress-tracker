(() => {
    const page = document.getElementById("offline-preparation");
    if (!page) return;

    const store = globalThis.PTOfflineStore;
    const status = document.getElementById("offline-status");
    const download = document.getElementById("offline-download");
    const login = document.getElementById("offline-login");
    const library = document.getElementById("offline-library");
    const search = document.getElementById("offline-search");
    const list = document.getElementById("offline-library-list");
    const workouts = document.getElementById("offline-active-workouts");
    const links = document.getElementById("offline-workout-links");

    let snapshot = null;
    let accountId = null;
    let locked = false;
    let revision = 0;

    function renderLibrary() {
        list.replaceChildren();

        const query = search.value.trim().toLocaleLowerCase();

        for (const definition of snapshot?.definitions || []) {
            if (!definition.display_name.toLocaleLowerCase().includes(query)) {
                continue;
            }

            const item = document.createElement("li");
            item.textContent = definition.display_name;
            list.append(item);
        }

        if (snapshot && !list.children.length) {
            const item = document.createElement("li");
            item.textContent = "No matching exercises.";
            list.append(item);
        }
    }

    async function render() {
        const currentRevision = ++revision;
        const data = snapshot;

        library.hidden = !data;
        workouts.hidden = !data?.active_workouts.length;
        links.replaceChildren();

        document.getElementById("offline-account").textContent =
            data?.account.username || "";

        document.getElementById("offline-downloaded").textContent = data
            ? `Downloaded: ${new Date(data.generated_at).toLocaleString()}`
            : "";

        document.getElementById("offline-summary").textContent = data
            ? `${data.definitions.length} exercises · `
                + `${data.active_workouts.length} active workouts`
            : "";

        renderLibrary();

        for (const workout of data?.active_workouts || []) {
            const path = `/gym/workouts/${workout.id}/`;
            const saved = await store.getWorkoutPage(path);

            if (currentRevision !== revision) return;

            const item = document.createElement("li");
            const link = document.createElement("a");
            link.href = path;
            link.textContent = workout.title;

            const availability = document.createElement("span");
            availability.className = "muted";
            availability.textContent = saved
                ? " · Available offline"
                : " · Open online to prepare";

            item.append(link, availability);
            links.append(item);
        }
    }

    async function fetchJSON(url) {
        const response = await fetch(url, {
            credentials: "same-origin",
            cache: "no-store",
            signal: AbortSignal.timeout(10000),
        });

        if (response.status === 401) {
            const error = new Error("Log in to access your saved data.");
            error.loginRequired = true;
            throw error;
        }

        if (!response.ok) {
            throw new Error(`Request failed (${response.status}).`);
        }

        return response.json();
    }

    async function requireLogin() {
        locked = true;
        accountId = null;
        snapshot = null;
        download.disabled = true;
        login.hidden = false;

        await render();
        status.textContent = "Log in to access your saved offline data.";
        await store.lock();
    }

    async function prepareWorker() {
        if (!window.isSecureContext || !("serviceWorker" in navigator)) {
            throw new Error("Offline support requires HTTPS or localhost.");
        }

        const existing = await navigator.serviceWorker.getRegistration("/");

        if (existing?.active) {
            existing.update().catch(console.warn);
            return;
        }

        let timer;

        try {
            await Promise.race([
                (async () => {
                    await navigator.serviceWorker.register(
                        page.dataset.workerUrl,
                        { scope: "/", updateViaCache: "none" },
                    );
                    await navigator.serviceWorker.ready;
                })(),
                new Promise((resolve, reject) => {
                    timer = setTimeout(
                        () => reject(new Error(
                            "Offline support installation timed out.",
                        )),
                        20000,
                    );
                }),
            ]);
        } finally {
            clearTimeout(timer);
        }
    }

    download.addEventListener("click", async () => {
        download.disabled = true;
        status.textContent = "Refreshing saved library…";

        try {
            const data = await fetchJSON(page.dataset.snapshotUrl);

            if (locked || String(data.account.id) !== String(accountId)) {
                throw new Error("Your account changed. Reload this page.");
            }

            await store.saveSnapshot(data);
            if (locked) return;

            snapshot = data;
            await render();

            status.textContent =
                "Library saved. Open a workout online to prepare its pages.";
        } catch (error) {
            if (error.loginRequired) {
                await requireLogin();
                return;
            }

            status.textContent =
                `${error.message} Previous saved data has been kept.`;
        } finally {
            download.disabled = locked || !accountId;
        }
    });

    search.addEventListener("input", renderLibrary);

    navigator.serviceWorker?.addEventListener("message", event => {
        if (event.data?.type === "offline-account-locked") {
            requireLogin().catch(console.error);
        }
    });

    async function initialise() {
        snapshot = await store.getActiveSnapshot();
        await render();

        status.textContent = snapshot
            ? "Saved data is available. Checking the connection…"
            : "Checking your account…";

        try {
            const session = await fetchJSON(page.dataset.sessionUrl);
            if (locked) return;

            accountId = session.account.id;
            await store.activateAccount(accountId);
            snapshot = await store.getSnapshot(accountId);
            await render();
            await prepareWorker();

            if (locked) return;

            download.disabled = false;
            status.textContent =
                "Connected. Open a workout to prepare its offline pages.";
        } catch (error) {
            if (error.loginRequired) {
                await requireLogin();
                return;
            }

            status.textContent = snapshot
                ? "Showing saved data. Prepared workouts can open offline."
                : error.message;
        }
    }

    initialise().catch(error => {
        status.textContent = `Device storage is unavailable. ${error.message}`;
        download.disabled = true;
    });
})();