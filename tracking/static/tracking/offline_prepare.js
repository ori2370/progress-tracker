(() => {
    const page = document.querySelector("#offline-preparation");
    if (!page) return;

    const store = globalThis.PTOfflineStore;
    const status = document.querySelector("#offline-status");
    const account = document.querySelector("#offline-account");
    const downloaded = document.querySelector("#offline-downloaded");
    const summary = document.querySelector("#offline-summary");
    const download = document.querySelector("#offline-download");
    const login = document.querySelector("#offline-login");
    const library = document.querySelector("#offline-library");
    const list = document.querySelector("#offline-library-list");
    const search = document.querySelector("#offline-search");

    let snapshot = null;
    let accountId = null;
    let locked = false;
    let workerReady = false;

    function renderLibrary() {
        list.replaceChildren();

        if (!snapshot) return;

        const query = search.value.trim().toLocaleLowerCase();
        const matches = snapshot.definitions.filter(definition => (
            definition.display_name.toLocaleLowerCase().includes(query)
        ));

        matches.forEach(definition => {
            const item = document.createElement("li");
            item.textContent = definition.display_name;
            list.append(item);
        });

        if (!matches.length) {
            const item = document.createElement("li");
            item.textContent = "No matching exercises.";
            list.append(item);
        }
    }

    function renderSnapshot() {
        library.hidden = !snapshot;
        downloaded.textContent = "";
        summary.textContent = "";

        if (!snapshot) {
            account.textContent = "";
            list.replaceChildren();
            return;
        }

        account.textContent = snapshot.account.username;
        downloaded.textContent =
            `Downloaded: ${new Date(snapshot.generated_at).toLocaleString()}`;

        const templateCount = snapshot.routines.reduce(
            (total, routine) => total + routine.templates.length,
            0
        );

        summary.textContent =
            `${snapshot.definitions.length} exercises · `
            + `${templateCount} templates · `
            + `${snapshot.active_workouts.length} active workouts`;

        renderLibrary();
        window.dispatchEvent(new Event("pt-offline-data-ready"));
    }

    async function fetchJSON(url) {
        const response = await fetch(url, {
            credentials: "same-origin",
            cache: "no-store",
            signal: AbortSignal.timeout(10000),
        });

        if (response.status === 401) {
            const error = new Error("Log in to access your offline data.");
            error.loginRequired = true;
            throw error;
        }

        if (!response.ok) {
            throw new Error("The server could not prepare the download.");
        }

        return response.json();
    }

    async function registerWorker() {
        if (!window.isSecureContext || !("serviceWorker" in navigator)) {
            throw new Error(
                "Offline preparation requires HTTPS or localhost."
            );
        }
        const existing = await navigator.serviceWorker.getRegistration("/");

        if (existing?.active?.state === "activated") {
            workerReady = true;

            // Check for updates without blocking the existing offline support.
            existing.update().catch(error => {
                console.warn("Offline worker update failed:", error);
            });

            return;
        }
        status.textContent = "Preparing offline support…";

        const registration = await new Promise((resolve, reject) => {
            const timeout = setTimeout(() => {
                reject(new Error(
                    "Offline registration timed out. Reload while online."
                ));
            }, 20000);

            navigator.serviceWorker.register(
                page.dataset.workerUrl,
                {
                    scope: "/",
                    updateViaCache: "none",
                }
            ).then(
                result => {
                    clearTimeout(timeout);
                    resolve(result);
                },
                error => {
                    clearTimeout(timeout);
                    reject(error);
                }
            );
        });

        // An activated worker can serve this page while an update installs.
        if (registration.active?.state === "activated") {
            workerReady = true;
            return;
        }

        const worker = (
            registration.installing
            || registration.waiting
            || registration.active
        );

        if (!worker) {
            throw new Error("Offline screen installation failed.");
        }

        await new Promise((resolve, reject) => {
            let timeout;

            const finish = error => {
                clearTimeout(timeout);
                worker.removeEventListener("statechange", check);

                if (error) reject(error);
                else resolve();
            };

            const check = () => {
                if (worker.state === "activated") {
                    finish();
                } else if (worker.state === "redundant") {
                    finish(new Error(
                        "Offline installation failed. Retry online."
                    ));
                }
            };

            timeout = setTimeout(() => {
                finish(new Error(
                    "Offline installation timed out. Retry online."
                ));
            }, 20000);

            worker.addEventListener("statechange", check);
            check();
        });

        workerReady = true;
    }

    async function requireLogin() {
        locked = true;
        accountId = null;
        snapshot = null;
        download.disabled = true;
        login.hidden = false;
        await store.lock();
        renderSnapshot();
        status.textContent = "Log in to access your saved offline data.";
    }

    download.addEventListener("click", async () => {
        download.disabled = true;
        status.textContent = "Downloading…";

        try {
            const data = await fetchJSON(page.dataset.snapshotUrl);

            if (locked || String(data.account.id) !== String(accountId)) {
                throw new Error("Your account changed. Reload this page.");
            }

            await store.saveSnapshot(data);

            if (locked) return;

            snapshot = data;
            renderSnapshot();
            status.textContent = "Download saved on this device.";
        } catch (error) {
            if (error.loginRequired) {
                await requireLogin();
                return;
            }

            status.textContent =
                `${error.message} Any previous download has been kept.`;
        } finally {
            download.disabled = locked || !accountId || !workerReady;
        }
    });

    search.addEventListener("input", renderLibrary);

    navigator.serviceWorker?.addEventListener("message", event => {
        if (event.data?.type === "offline-account-locked") {
            requireLogin().catch(() => {
                location.reload();
            });
        }
    });

    async function initialise() {
        try {
            const session = await fetchJSON(page.dataset.sessionUrl);

            accountId = session.account.id;
            await store.activateAccount(accountId);
            snapshot = await store.getSnapshot(accountId);
            renderSnapshot();

            await registerWorker();

            status.textContent = snapshot
                ? "Saved data is available. Download again to refresh it."
                : "Ready to download your workout data.";
            download.disabled = false;
        } catch (error) {
            if (error.loginRequired) {
                await requireLogin();
                return;
            }

            snapshot = await store.getActiveSnapshot();
            renderSnapshot();

            console.error("Offline preparation failed:", error);

            status.textContent = snapshot
                ? `${error.message} Showing the saved download.`
                : error.message;
        }
    }

    initialise().catch(() => {
        status.textContent =
            "Device storage is unavailable. Offline preparation could not finish.";
        download.disabled = true;
    });
})();