const manifest = {"name":"Steam Artwork Saver"};
const API_VERSION = 3;
const internalAPIConnection = window.__DECKY_SECRET_INTERNALS_DO_NOT_USE_OR_YOU_WILL_BE_FIRED_deckyLoaderAPIInit;
if (!internalAPIConnection) {
    throw new Error('[@decky/api]: Failed to connect to the loader as as the loader API was not initialized. This is likely a bug in Decky Loader.');
}
let api;
try {
    api = internalAPIConnection.connect(API_VERSION, manifest.name);
}
catch {
    api = internalAPIConnection.connect(1, manifest.name);
    console.warn(`[@decky/api] Requested API version ${API_VERSION} but the running loader only supports version 1. Some features may not work.`);
}
if (api._version != API_VERSION) {
    console.warn(`[@decky/api] Requested API version ${API_VERSION} but the running loader only supports version ${api._version}. Some features may not work.`);
}
const callable = api.callable;
const addEventListener = api.addEventListener;
const removeEventListener = api.removeEventListener;
const toaster = api.toaster;
const definePlugin = (fn) => {
    return (...args) => {
        return fn(...args);
    };
};

// Self-contained so it can also run, read-only, in Steam's separate community webview.
function scanArtwork(includeRecent = false, strict = false, target) {
    const view = target || window;
    const doc = view.document;
    const viewport = Math.max(1, view.innerWidth * view.innerHeight);
    const active = doc.visibilityState !== 'hidden' && doc.hasFocus();
    const found = new Map();
    function add(raw, width, height, score, title = "", geometry = {}) {
        try {
            const u = new URL(raw, view.location.href);
            const host = u.hostname.toLowerCase();
            if (!/^(?:https?:)$/.test(u.protocol) || u.username || u.password || u.port ||
                !(/^(?:[a-z0-9-]+\.)*steamusercontent\.com$/.test(host) ||
                    /^steamuserimages-[a-z0-9-]+\.akamaihd\.net$/.test(host)) ||
                !/^\/ugc\/\d+\/[a-f0-9]{20,128}\/?$/i.test(u.pathname))
                return false;
            u.protocol = 'https:';
            u.hash = '';
            const preview = u.href;
            const key = u.pathname.replace(/\/$/, '').toLowerCase();
            for (const k of Array.from(u.searchParams.keys())) {
                if (/^(imw|imh|ima|impolicy|imcolor|letterbox|output-format|quality|width|height)$/i.test(k))
                    u.searchParams.delete(k);
            }
            const c = { url: u.href, preview, width, height, score, fraction: score / viewport, title, ...geometry };
            const old = found.get(key);
            // The visible <img> is more reliable than an ancestor link or backdrop.
            if (!old || old.score < score || (c.kind === "img" && old.kind !== "img" && c.score >= old.score * 0.8))
                found.set(key, c);
            else if (!old.title && c.title)
                old.title = c.title;
            return true;
        }
        catch {
            return false; /* not an image URL */
        }
    }
    function artworkTitle(el) {
        function clean(s) {
            const t = (s || "").trim();
            return t && t.length <= 180 && !/^https?:/i.test(t) && !/^(?:image|artwork|screenshot|steam|изображение|иллюстрация|https?:\/\/)$/i.test(t) ? t : "";
        }
        const explicit = clean(el.getAttribute("data-title")) || clean(el.getAttribute("alt")) || clean(el.getAttribute("title"));
        if (explicit)
            return explicit;
        const modal = el.closest('[role="dialog"], [class*="ScreenshotModal"], [class*="ArtworkModal"]');
        const heading = modal?.querySelector('[class*="Title"], h1, h2, [role="heading"]');
        const title = clean(heading?.textContent);
        if (title)
            return title;
        if (view.location.hostname === "steamcommunity.com" && view.location.pathname.includes("/sharedfiles/filedetails")) {
            return clean(doc.querySelector(".workshopItemTitle,.screenshotTitle,.sharedfileTitle")?.textContent);
        }
        return "";
    }
    function area(el) {
        const r = el.getBoundingClientRect();
        let w = Math.max(0, Math.min(view.innerWidth, r.right) - Math.max(0, r.left));
        let h = Math.max(0, Math.min(view.innerHeight, r.bottom) - Math.max(0, r.top));
        if (w < 70 || h < 70 || r.width < 100 || r.height < 100)
            return null;
        const style = view.getComputedStyle(el);
        if (style.display === 'none' || style.visibility !== 'visible' || Number(style.opacity) === 0)
            return null;
        let exposed = 1;
        // Automatic save trusts only foreground pixels. Manual mode keeps the
        // broader candidate list because the Decky side menu may cover the art.
        if (typeof doc.elementFromPoint === 'function') {
            let hits = 0;
            for (const fx of [0.2, 0.5, 0.8])
                for (const fy of [0.2, 0.5, 0.8]) {
                    const top = doc.elementFromPoint(Math.max(0, r.left) + w * fx, Math.max(0, r.top) + h * fy);
                    if (!top)
                        continue;
                    if (top === el || el.contains(top))
                        hits++;
                    else if (top.contains(el)) {
                        // A tightly fitting parent can receive the hit instead of an image
                        // when Steam sets pointer-events:none. Do not trust page containers.
                        const b = top.getBoundingClientRect();
                        if (b.width * b.height <= r.width * r.height * 1.35)
                            hits++;
                    }
                }
            exposed = hits / 9;
            if (strict && exposed < 0.45)
                return null;
        }
        const x = Math.max(0, r.left) + w / 2, y = Math.max(0, r.top) + h / 2;
        const modal = !!el.closest('[role="dialog"], [aria-modal="true"], [class*="ScreenshotModal"], [class*="ArtworkModal"], [class*="Fullscreen"], [class*="FullScreen"], [class*="Lightbox"], [class*="ImageViewer"]') || !!doc.fullscreenElement?.contains(el);
        return { width: Math.round(r.width), height: Math.round(r.height), score: w * h * (strict ? exposed : 1),
            geometry: { fraction: w * h / viewport, foreground: exposed, heightShare: h / view.innerHeight, widthShare: w / view.innerWidth,
                cx: x / view.innerWidth, cy: y / view.innerHeight, modal } };
    }
    const roots = [doc];
    for (let ri = 0; ri < roots.length && ri < 30; ri++) {
        const root = roots[ri];
        for (const el of Array.from(root.querySelectorAll('img, [style], [class], a[href]')).slice(0, 12000)) {
            if (el.closest('[data-artwork-saver]'))
                continue; // Exclude our own preview cards.
            if (el.shadowRoot)
                roots.push(el.shadowRoot);
            if (el.tagName === "IMG") {
                const img = el;
                if (!img.currentSrc && !img.src)
                    continue;
                // A responsive <img> may have a different src attribute. Only
                // currentSrc is actually displayed; do not create a second candidate.
                const a = area(el);
                if (!a)
                    continue;
                const geometry = { ...a.geometry, kind: "img" };
                add(img.currentSrc || img.src, img.naturalWidth || a.width, img.naturalHeight || a.height, a.score, artworkTitle(el), geometry);
            }
            else {
                const inline = el.getAttribute('style') || '';
                const bg = view.getComputedStyle(el).backgroundImage || "";
                const link = el.tagName === "A" && !el.querySelector?.("img") ? el.href : "";
                if (!inline.includes("url(") && !bg.includes("url(") && !link)
                    continue;
                const a = area(el);
                if (!a)
                    continue;
                if (inline.includes('url(') || bg.includes('url(')) {
                    for (const m of bg.matchAll(/url\(\s*["']?([^"')]+)["']?\s*\)/g))
                        add(m[1], a.width, a.height, a.score * 0.96, artworkTitle(el), { ...a.geometry, kind: "background" });
                }
                if (link)
                    add(link, a.width, a.height, a.score * 0.8, artworkTitle(el), { ...a.geometry, kind: "link" });
            }
        }
    }
    let fallback = false;
    if (!found.size && includeRecent) {
        fallback = true;
        const entries = view.performance.getEntriesByType('resource').slice(-600).reverse();
        entries.forEach((entry, i) => add(entry.name, 0, 0, 600 - i));
    }
    return { items: Array.from(found.values()).sort((a, b) => b.score - a.score).slice(0, 12), fallback, active };
}

const CHORDS = { triple_l5: [], double_l5: [], steam_r4: [], rear: [32, 33], sticks: [25, 41], off: [] };
const LABELS = { triple_l5: "L5 × 3", double_l5: "L5 × 2", steam_r4: "STEAM + R4", rear: "L5 + R5", sticks: "L3 + R3", off: "Выключено" };
const SCREEN_LABELS = { triple_r5: "R5 × 3", double_r5: "R5 × 2", steam_l4: "STEAM + L4", screen: "L4 + R4", off: "Выключено" };
function chooseArtwork(items) {
    // A portrait may fill most of the height but only a narrow part of the screen.
    const big = (x) => Number.isFinite(x.fraction) && (x.fraction >= 0.10 ||
        (x.fraction >= 0.055 && (x.heightShare ?? 0) >= 0.65 && (x.widthShare ?? 0) >= 0.085));
    const viable = items.filter(big).sort((a, b) => b.fraction - a.fraction);
    if (!viable.length)
        return null;
    // If a responsive IMG sits on top of a background or link for the same
    // display rectangle, the IMG's currentSrc is the picture actually rendered.
    const candidates = viable.filter(x => !(x.kind === "background" || x.kind === "link") || !viable.some(y => y.kind === "img" && typeof x.cx === "number" && typeof x.cy === "number" &&
        Math.abs(x.cx - (y.cx ?? -2)) < 0.035 && Math.abs(x.cy - (y.cy ?? -2)) < 0.035 &&
        y.fraction >= x.fraction * 0.8 && y.fraction <= x.fraction * 1.25));
    if (!candidates.length)
        return null;
    const centered = (x) => Math.abs((x.cx ?? 0.5) - 0.5) <= 0.36 && Math.abs((x.cy ?? 0.5) - 0.5) <= 0.35;
    const full = (x) => centered(x) && ((x.heightShare ?? 0) >= 0.61 || (x.widthShare ?? 0) >= 0.70);
    const dominant = (list, ratio = 1.6) => list.length > 0 && (list.length === 1 || list[0].fraction >= list[1].fraction * ratio) ? list[0] : null;
    // Prefer known fullscreen/dialog content over a gallery behind it.
    const modal = candidates.filter(x => x.modal && (full(x) || x.fraction >= 0.15));
    const chosenModal = dominant(modal, 1.25);
    if (chosenModal)
        return chosenModal;
    if (modal.length > 1)
        return null;
    const foreground = candidates.filter(x => full(x) && (x.foreground ?? 0) >= 0.55);
    const chosenForeground = dominant(foreground, 1.20);
    if (chosenForeground)
        return chosenForeground;
    const direct = dominant(candidates);
    if (direct)
        return direct;
    // When Steam's hit test sees a transparent overlay rather than the IMG,
    // geometry still distinguishes a single tall/large picture from thumbnails.
    const fullSize = candidates.filter(full);
    const chosenFull = dominant(fullSize, 1.25);
    if (chosenFull)
        return chosenFull;
    return null; // Two genuinely comparable artworks: do not download at random.
}
class ChordDetector {
    constructor(choice, fire, waitMs = 450) {
        this.fire = fire;
        this.waitMs = waitMs;
        this.states = new Map();
        this.timer = null;
        this.choice = choice;
    }
    setChoice(choice) { this.choice = choice; this.reset(); }
    reset() { if (this.timer !== null)
        clearTimeout(this.timer); this.timer = null; this.states.clear(); }
    event(controller, button, pressed) {
        const chord = CHORDS[this.choice];
        if (!Number.isInteger(controller) || !chord.includes(button) || !chord.length)
            return;
        let state = this.states.get(controller);
        if (!state) {
            state = { buttons: new Map(), fired: false };
            this.states.set(controller, state);
        }
        if (pressed) {
            // Repeated messages do not reset the initial timestamp.
            if (!state.buttons.has(button))
                state.buttons.set(button, Date.now());
        }
        else {
            state.buttons.delete(button);
            if (this.timer !== null) {
                clearTimeout(this.timer);
                this.timer = null;
            }
            // Both buttons must be released before another download.
            if (!state.buttons.size) {
                this.states.delete(controller);
            }
            return;
        }
        if (!chord.every(b => state.buttons.has(b)) || state.fired || this.timer !== null)
            return;
        const times = chord.map(b => state.buttons.get(b));
        // Stale press from a focus change can't combine with a new press.
        if (Math.max(...times) - Math.min(...times) > 1000)
            return;
        this.timer = setTimeout(() => {
            this.timer = null;
            if (!state.fired && chord.every(b => state.buttons.has(b))) {
                state.fired = true;
                this.fire();
            }
        }, this.waitMs);
    }
    accept(...args) {
        const parse = (a) => {
            if (typeof a[0] !== "number" || typeof a[1] !== "number" ||
                !(typeof a[2] === "boolean" || a[2] === 0 || a[2] === 1))
                return;
            this.event(a[0], a[1], Boolean(a[2]));
        };
        if (typeof args[0] === "number")
            parse(args);
        else if (Array.isArray(args[0])) {
            if (typeof args[0][0] === "number")
                parse(args[0]);
            else
                for (const v of args[0])
                    if (Array.isArray(v))
                        parse(v);
        }
    }
}

const scanWeb = callable("scan_community");
async function findArtwork(scope) {
    if (scope?.direct) {
        try {
            const path = (raw) => new URL(raw).pathname.replace(/\/+$/, "").toLowerCase();
            const imagePath = path(scope.page);
            // A direct Steam image can be downloaded even when CEF does not expose
            // its standalone image document as a debuggable tab.
            const direct = { url: scope.page, preview: scope.page, width: 0, height: 0, score: 1, fraction: 1 };
            const web = await scanWeb().catch(() => ({ items: [] }));
            const same = (web.items || []).find(x => { try {
                return path(x.url) === imagePath;
            }
            catch {
                return false;
            } });
            return { selected: same ? { ...direct, title: same.title, width: same.width, height: same.height } : direct, detail: "прямая ссылка Steam" + (same?.title ? " · название найдено" : "") };
        }
        catch {
            return { selected: null, detail: "не удалось проверить прямую ссылку Steam" };
        }
    }
    const windows = [];
    const add = (label, view) => {
        if (view && !windows.some(x => x.view === view))
            windows.push({ label, view });
    };
    // Both the button and HID shortcut use this identical lookup.
    try {
        add("SP", DFL.findSP());
    }
    catch { }
    try {
        add("фокус", window.SteamUIStore?.GetFocusedWindowInstance()?.BrowserWindow);
    }
    catch { }
    add("UI", window);
    try {
        for (const instance of window.SteamUIStore?.WindowStore?.SteamUIWindows || []) {
            const view = instance.BrowserWindow;
            if (view?.document.visibilityState !== "hidden" && view?.document.hasFocus())
                add("окно Steam", view);
        }
    }
    catch { }
    const details = [];
    for (const entry of scope ? [] : windows) {
        try {
            if (entry.view.document.visibilityState === "hidden")
                continue;
            // Use the same non-strict DOM scan as the working manual mode.
            const raw = scanArtwork(false, false, entry.view).items;
            let selected = chooseArtwork(raw);
            details.push(entry.label + ": " + raw.length);
            if (selected)
                return { selected, detail: details.join(" · ") };
            // Importantly: try another method when the selection is ambiguous,
            // not merely when zero URLs were found.
            if (raw.length) {
                const strict = scanArtwork(false, true, entry.view).items;
                selected = chooseArtwork(strict);
                details.push("передний план: " + strict.length);
                if (selected)
                    return { selected, detail: details.join(" · ") };
            }
        }
        catch {
            details.push(entry.label + ": недоступно");
        }
    }
    try {
        // Steam Community webviews can report document.hasFocus() === false
        // even while their artwork is displayed. The manual path works on Deck.
        const web = scope?.external && !scope.page ? await scanWeb(null, true) : scope ? await scanWeb(scope.page) : await scanWeb();
        const items = web.items || [];
        details.push("браузер: " + items.length);
        if (web.diagnostic)
            details.push(web.diagnostic);
        const selected = chooseArtwork(items);
        if (selected)
            return { selected, detail: details.join(" · ") };
        if (web.error)
            details.push(web.error);
        // The full-size viewer can navigate independently from the initial URL.
        // Retry a uniquely visible media target only on ExternalWeb.
        if (scope?.external && scope.page && !items.length) {
            const fallback = await scanWeb(null, true);
            const alternate = chooseArtwork(fallback.items || []);
            details.push("внешняя вкладка: " + (fallback.items || []).length);
            if (fallback.diagnostic)
                details.push(fallback.diagnostic);
            if (alternate)
                return { selected: alternate, detail: details.join(" · ") };
            if (fallback.error)
                details.push(fallback.error);
        }
    }
    catch {
        details.push("браузер: недоступен");
    }
    return { selected: null, detail: details.join(" · ") };
}

// ExternalWeb frequently opens the image itself on Steam's UGC CDN, not
// a community HTML page. Match exactly the same host/path allowlist as Python.
function isSteamImage(raw) {
    if (typeof raw !== "string")
        return false;
    try {
        const u = new URL(raw);
        return /^(https?:)$/.test(u.protocol) && !u.username && !u.password && !u.port &&
            (/^(?:[a-z0-9-]+\.)*steamusercontent\.com$/i.test(u.hostname) || /^steamuserimages-[a-z0-9-]+\.akamaihd\.net$/i.test(u.hostname)) &&
            /^\/ugc\/\d+\/[a-f0-9]{20,128}\/?$/i.test(u.pathname);
    }
    catch {
        return false;
    }
}
function addressLabel(raw) {
    try {
        if (typeof raw !== "string" || !raw)
            return "адрес неизвестен";
        if (isSteamImage(raw))
            return "Steam CDN /ugc";
        const u = new URL(raw);
        return (u.hostname + u.pathname.replace(/\/(id|profiles)\/[^/]+/, "/$1/…")).slice(0, 100);
    }
    catch {
        return "адрес неизвестен";
    }
}
// Accept only the Steam Community sections that contain user artwork/screenshots.
// A shared file's actual category is checked in the browser scanner.
function mediaPage(raw) {
    if (isSteamImage(raw))
        return "direct";
    try {
        const u = new URL(raw);
        if (u.protocol !== "https:" && u.protocol !== "http:")
            return null;
        if (!["steamcommunity.com", "www.steamcommunity.com"].includes(u.hostname.toLowerCase()) || u.username || u.password || u.port)
            return null;
        const path = u.pathname.toLowerCase().replace(/\/+$/, "");
        if (path === "/sharedfiles/filedetails" && /^\d+$/.test(u.searchParams.get("id") || ""))
            return "details";
        if (/^\/(?:app\/\d+|id\/[^/]+|profiles\/\d+)\/(?:images|artwork|screenshots)$/.test(path))
            return "gallery";
        if (/^\/(?:app\/\d+|id\/[^/]+|profiles\/\d+)$/.test(path) && /^(images|artwork|screenshots)$/.test(u.searchParams.get("section") || ""))
            return "gallery";
    }
    catch { }
    return null;
}
function pageKey(raw) {
    try {
        const u = new URL(raw);
        return u.hostname.replace(/^www\./, "").toLowerCase() + u.pathname.toLowerCase().replace(/\/+$/, "") +
            "|" + (u.searchParams.get("id") || "") + "|" + (u.searchParams.get("appid") || "") + "|" + (u.searchParams.get("section") || "");
    }
    catch {
        return "";
    }
}
function routePath(raw) {
    if (typeof raw !== "string" || !raw)
        return "";
    try {
        return new URL(raw, "https://steamloopback.host").pathname.replace(/^\/routes(?=\/)/, "").replace(/\/+$/, "") || "/";
    }
    catch {
        return "";
    }
}
function browserRoute(route) {
    return /^\/(?:steamweb|steamwebtab|externalweb|community|browser)(?:\/|$)/i.test(route);
}
// Steam's navigation state is independent of document.hasFocus() in its
// separate webview. Never reintroduce the old focus rejection.
function getMediaContext(allowMenu = false) {
    try {
        const sp = (() => { try {
            return DFL.findSP();
        }
        catch {
            return undefined;
        } })();
        const store = window.SteamUIStore || sp?.SteamUIStore || DFL.Router;
        if (!store)
            return { scope: null, detail: "контекст Steam недоступен" };
        let main = store.WindowStore?.GamepadUIMainWindowInstance;
        if (!main) {
            try {
                main = store.GetFocusedWindowInstance?.();
            }
            catch { }
        }
        const root = main?.BrowserWindow || sp || window;
        const history = main?.m_history;
        const route = routePath(history?.location?.pathname || main?.m_locationPathname || root.location?.pathname);
        if (store.IsAnyAppRunning?.() === true || Boolean(store.MainRunningAppID) ||
            (Array.isArray(store.RunningApps) && store.RunningApps.length > 0))
            return { scope: null, detail: "игра запущена" };
        if (store.GetShowingLockScreen?.() === true)
            return { scope: null, detail: "экран заблокирован" };
        if (!allowMenu && main?.MenuStore?.IsAnySideMenuVisible?.() === true)
            return { scope: null, detail: "меню Steam открыто" };
        // Main route must be web/community, not the library, settings or preferences.
        const context = store.NavigationManager?.m_ActiveContext || root.FocusNavController?.m_ActiveContext;
        const view = context?.m_activeBrowserView;
        const activeURL = (view?.URL || view?.m_URL || "");
        const manager = root.MainWindowBrowserManager || sp?.MainWindowBrowserManager || window.MainWindowBrowserManager;
        // Some releases show community pages in a browser attached to app details;
        // only allow this if Steam explicitly has an active browser for the media.
        const attached = /^\/library\/app\/\d+(?:\/|$)/.test(route) && Boolean(mediaPage(activeURL)) && context?.BIsActive?.() === true;
        if (!browserRoute(route) && !attached)
            return { scope: null, detail: "раздел " + (route || "неизвестен") };
        // ExternalWeb has a separate browser from the normal Steam store manager.
        // On Deck, its route is /externalweb and the normal manager URL may be
        // stale (confirmed by the 0.7.0 device diagnostics).
        if (/^\/externalweb(?:\/|$)/i.test(route)) {
            const locationState = history?.location?.state;
            const nativeState = root.history?.state?.state || root.history?.state;
            const stateURL = locationState?.strURL || locationState?.url || nativeState?.strURL || nativeState?.url || "";
            // If the route explicitly identifies a non-Steam webpage, never scan
            // other browser tabs. A Steam shell or stale manager is not evidence
            // that the dedicated ExternalWeb view is outside a media gallery.
            if (typeof stateURL === "string" && /^https?:/i.test(stateURL) && !isSteamImage(stateURL)) {
                try {
                    const u = new URL(stateURL);
                    if (!["steamcommunity.com", "www.steamcommunity.com", "steamloopback.host"].includes(u.hostname))
                        return { scope: null, detail: route + " · внешний сайт: " + addressLabel(stateURL) };
                }
                catch { }
            }
            const direct = [activeURL, stateURL].find(v => isSteamImage(v));
            if (direct)
                return { scope: { page: direct, external: true, direct: true, route, key: route + "|" + pageKey(direct) }, detail: route + " · прямое изображение Steam" };
            const exact = [activeURL, stateURL].find(v => typeof v === "string" && mediaPage(v));
            if (exact)
                return { scope: { page: exact, external: true, route, key: route + "|" + pageKey(exact) }, detail: route + " · галерея Steam" };
            // Only for the confirmed ExternalWeb route: ask CDP for a single
            // visible Steam media page instead of trusting unrelated store state.
            return { scope: { page: "", external: true, route, key: route + "|external|" + (history?.location?.key || "") + "|" + pageKey(stateURL || activeURL) }, detail: route + " · поиск вкладки изображений · " + addressLabel(stateURL || activeURL) };
        }
        const currentURL = activeURL || manager?.m_URL || "";
        const category = mediaPage(currentURL);
        if (!category)
            return { scope: null, detail: route + " · " + (currentURL ? "не раздел изображений: " + addressLabel(currentURL) : "адрес вкладки неизвестен") };
        return { scope: { page: currentURL, direct: category === "direct", route, key: route + "|" + pageKey(currentURL) }, detail: route + " · " + (category === "gallery" ? "галерея" : "страница изображения") };
    }
    catch {
        return { scope: null, detail: "не удалось проверить текущий раздел Steam" };
    }
}

const captureScreen = callable("capture_screen");
const download = callable("save_image");
const folderCheck = callable("check_folder");
const configureRaw = callable("configure_hotkey");
const getRawStatus = callable("hotkey_status");
const KEY = "SteamArtworkSaver.hotkey.v4";
const SCREEN_KEY = "SteamArtworkSaver.screenChoice.v3";
async function withTimeout(promise, ms, message) {
    let timer;
    try {
        return await Promise.race([promise, new Promise((_, reject) => { timer = setTimeout(() => reject(new Error(message)), ms); })]);
    }
    finally {
        if (timer !== undefined)
            clearTimeout(timer);
    }
}
function initialChoice() {
    try {
        const saved = window.localStorage.getItem(KEY);
        if (saved === "triple_l5" || saved === "double_l5" || saved === "steam_r4" || saved === "rear" || saved === "sticks" || saved === "off")
            return saved;
    }
    catch { }
    return "triple_l5";
}
function initialScreen() {
    try {
        const saved = window.localStorage.getItem(SCREEN_KEY);
        if (saved === "triple_r5" || saved === "double_r5" || saved === "steam_l4" || saved === "screen" || saved === "off")
            return saved;
    }
    catch { }
    return "triple_r5";
}
class HotkeyService {
    constructor() {
        this.choice = initialChoice();
        this.screenChoice = initialScreen();
        this.screenStatus = "Скриншоты: ожидание комбинации";
        this.screenInput = "Проверка контроллера…";
        this.screenBusy = false;
        this.screenResultSeq = 0;
        this.available = false;
        this.status = "Горячая клавиша: ожидание Steam Input…";
        this.busy = false;
        this.folderStatus = "Проверка папки…";
        this.inputStatus = "Проверка физического контроллера…";
        this.searchDiagnostic = "";
        this.contextDiagnostic = "Последнее нажатие: ожидаю комбинацию.";
        this.rawActive = false;
        this.rawSeq = 0;
        this.rawPolling = false;
        this.lastTrigger = 0;
        this.configGeneration = 0;
        this.disposed = false;
        this.attempts = 0;
        this.listeners = new Set();
        this.detector = new ChordDetector(this.choice, () => { if (!this.rawActive)
            this.trigger("Steam Input"); });
        this.reset = () => this.detector.reset();
        this.register();
        try {
            this.rawEvent = addEventListener("artwork_hotkey", (seq, choice) => this.receiveRaw(seq, choice));
        }
        catch { }
        try {
            this.screenEvent = addEventListener("artwork_screen_result", result => this.applyScreenResult(result, true));
        }
        catch { }
        void this.configureInput();
        this.rawPoll = setInterval(() => void this.pollRaw(), 800);
        void this.checkFolder();
        window.addEventListener("blur", this.reset);
    }
    subscribe(listener) { this.listeners.add(listener); return () => { this.listeners.delete(listener); }; }
    changed() { for (const listener of this.listeners)
        listener(); }
    update(status) { this.status = status; this.changed(); }
    select(choice) {
        this.choice = choice;
        this.detector.setChoice(choice);
        try {
            window.localStorage.setItem(KEY, choice);
        }
        catch { }
        void this.configureInput();
        this.changed();
    }
    selectScreen(choice) {
        this.screenChoice = choice;
        try {
            window.localStorage.setItem(SCREEN_KEY, choice);
        }
        catch { }
        void this.configureInput();
        this.changed();
    }
    applyScreenResult(result, notify) {
        if (this.disposed || !result || !Number.isInteger(result.seq) || result.seq <= this.screenResultSeq)
            return;
        this.screenResultSeq = result.seq;
        if (result.ok && result.path && result.size) {
            this.screenStatus = "Скриншот сохранён: " + result.path +
                (result.width && result.height ? "\n" + result.width + " × " + result.height : "") +
                (result.method ? " · " + result.method : "");
            if (notify) {
                this.toast(result.path.split("/").pop() || "PNG", "Скриншот сделан");
                void this.checkFolder();
            }
        }
        else {
            this.screenStatus = "Скриншот: " + (result.error || "файл не записан");
        }
        this.changed();
    }
    async manualScreen() {
        if (this.disposed || this.screenBusy)
            return;
        this.screenBusy = true;
        this.screenStatus = "Захват экрана…";
        this.changed();
        try {
            const result = await withTimeout(captureScreen(), 55000, "Backend скриншота не ответил");
            if (!result.seq) {
                this.screenStatus = result.error || "Скриншот не выполнен";
                this.changed();
            }
            else
                this.applyScreenResult(result, true);
        }
        catch (error) {
            this.screenStatus = "Скриншот: " + String(error);
            this.changed();
        }
        finally {
            this.screenBusy = false;
            this.changed();
        }
    }
    trigger(source) {
        if (this.disposed || this.choice === "off" || this.busy || Date.now() - this.lastTrigger < 1300)
            return;
        this.lastTrigger = Date.now();
        void this.saveOpened();
    }
    receiveRaw(seq, choice) {
        if (this.disposed || choice !== this.choice || !Number.isInteger(seq) || seq <= this.rawSeq)
            return;
        this.rawSeq = seq;
        this.rawActive = true;
        this.trigger("HID");
    }
    displayRaw(info) {
        const active = info.active;
        this.rawActive = active;
        this.screenBusy = Boolean(info.screen_busy);
        const screenButtons = (this.screenChoice === "triple_r5" || this.screenChoice === "double_r5") ? ["R5"] : this.screenChoice === "steam_l4" ? ["STEAM", "L4"] : ["L4", "R4"];
        const artButtons = (this.choice === "triple_l5" || this.choice === "double_l5") ? ["L5"] : this.choice === "steam_r4" ? ["STEAM", "R4"] : this.choice === "sticks" ? ["L3", "R3"] : ["L5", "R5"];
        const state = (name, held) => name + (held ? " нажата" : " отпущена");
        const states = (names, a, b) => names.map((name, i) => state(name, i === 0 ? a : b)).join(" · ");
        this.screenInput = this.screenChoice !== "off"
            ? (active ? SCREEN_LABELS[this.screenChoice] + ": " + states(screenButtons, info.screen_left, info.screen_right) + "\nРаспознано комбинаций: " + (info.screen_seq ?? 0) : "HID: " + (info.error || "контроллер не подключён"))
            : "Горячая клавиша скриншотов выключена.";
        const label = LABELS[this.choice];
        const fallback = this.choice === "steam_r4" || (this.choice === "triple_l5" || this.choice === "double_l5") ? "Для " + label + " необходим HID." : "Steam Input: " + (this.available ? "подключён" : "недоступен");
        this.inputStatus = this.choice === "off" ? "Комбинация выключена." :
            active ? "Контроллер HID: подключён\n" + label + ": " + states(artButtons, info.left, info.right) + "\nРаспознано комбинаций: " + info.seq :
                info.nodes > 0 ? "Контроллер найден, ожидание HID-отчётов. " + fallback :
                    "HID: " + (info.error || "не подключён") + "\n" + fallback;
        this.changed();
    }
    async configureInput() {
        const generation = ++this.configGeneration;
        this.rawActive = false;
        try {
            const info = await withTimeout(configureRaw(this.choice, this.screenChoice), 8000, "Нет ответа backend HID");
            if (this.disposed || generation !== this.configGeneration)
                return;
            this.rawSeq = info.seq || 0;
            if (info.screen_result)
                this.applyScreenResult(info.screen_result, false);
            this.displayRaw(info);
        }
        catch (e) {
            if (!this.disposed) {
                this.inputStatus = "HID: " + String(e);
                this.changed();
            }
        }
    }
    async pollRaw() {
        if (this.disposed || this.rawPolling || (this.choice === "off" && this.screenChoice === "off"))
            return;
        this.rawPolling = true;
        try {
            const info = await withTimeout(getRawStatus(), 5000, "Нет ответа backend HID");
            if (this.disposed || info.choice !== this.choice || info.screen_choice !== this.screenChoice)
                return;
            if (info.seq < this.rawSeq)
                this.rawSeq = info.seq;
            if (info.seq > this.rawSeq && typeof info.age_ms === "number" && info.age_ms < 3000)
                this.receiveRaw(info.seq, info.choice);
            else if (info.seq > this.rawSeq)
                this.rawSeq = info.seq;
            if (info.screen_result)
                this.applyScreenResult(info.screen_result, typeof info.screen_result_age_ms === "number" && info.screen_result_age_ms < 15000);
            this.displayRaw(info);
        }
        catch (e) {
            this.rawActive = false;
            if (!this.disposed) {
                this.inputStatus = "HID: " + String(e) + "\nSteam Input: " + (this.available ? "подключён" : "недоступен");
                this.changed();
            }
        }
        finally {
            this.rawPolling = false;
        }
    }
    register() {
        if (this.disposed)
            return;
        try {
            const input = window.SteamClient?.Input;
            const register = input?.RegisterForControllerInputMessages;
            if (typeof register !== "function")
                throw new Error("Steam Input недоступен");
            const registration = register.call(input, (...args) => this.detector.accept(...args));
            if (typeof registration?.unregister !== "function")
                throw new Error("Нет подтверждения регистрации Steam Input");
            this.unregister = () => registration.unregister();
            this.available = true;
            this.update("Горячая клавиша подключена.");
            return;
        }
        catch { }
        if (++this.attempts < 12)
            this.retry = setTimeout(() => this.register(), 500);
        else
            this.update("Steam Input не подключён. Попробуй перезагрузить Steam или используй ручное сохранение.");
    }
    toast(body, title = "Steam Artwork Saver") { try {
        toaster.toast({ title, body, showToast: true });
    }
    catch { } }
    async checkFolder(notify = false) {
        this.folderStatus = "Проверка двух папок…";
        this.changed();
        try {
            const result = await withTimeout(folderCheck(), 10000, "Decky backend не ответил за 10 секунд");
            const artwork = result.artwork;
            const screenshots = result.screenshots;
            const display = (label, reply, path) => {
                return label + "\n" + (reply?.path || path) + "\n" +
                    (reply?.ok ? "Запись доступна · Файлов: " + (reply.count ?? 0) + (reply.latest ? "\nПоследний: " + reply.latest : "") :
                        "Ошибка: " + (reply?.error || result.error || "нет ответа для этой папки"));
            };
            this.folderStatus = display("Иллюстрации", artwork, "/home/deck/Pictures/Steam Artwork") + "\n\n" +
                display("Скриншоты", screenshots, "/home/deck/Pictures/Steam Screenshots");
            if (notify)
                this.toast(artwork?.ok && screenshots?.ok ? "Обе папки проверены, запись доступна." : "Проверка папок: есть ошибка. Подробности в Decky.");
        }
        catch (e) {
            this.folderStatus = "Папки: " + String(e);
            if (notify)
                this.toast(this.folderStatus);
        }
        this.changed();
    }
    async performSave(selected) {
        this.update("Скачивание оригинала…");
        const result = await withTimeout(download(selected.url, selected.preview, selected.title || ""), 75000, "Decky backend не подтвердил запись за 75 секунд. Проверь папку.");
        if (this.disposed)
            return;
        if (!result.ok || !result.path || !result.size)
            throw new Error(result.error || "Запись файла не подтверждена");
        const msg = "Сохранено (" + Math.round(result.size / 1024) + " КБ): " + result.path;
        this.update(msg);
        this.toast(result.path.split("/").pop() || "Файл сохранён", "Изображение сохранено");
        await this.checkFolder();
    }
    async saveSelected(selected) {
        if (this.busy || this.disposed)
            return;
        this.busy = true;
        this.changed();
        try {
            await this.performSave(selected);
        }
        catch (e) {
            const msg = "Ошибка сохранения: " + String(e);
            this.update(msg);
        }
        finally {
            this.busy = false;
            this.changed();
        }
    }
    async saveOpened() {
        if (this.busy || this.disposed || this.choice === "off")
            return;
        const start = getMediaContext();
        this.contextDiagnostic = "Последнее нажатие: " + start.detail;
        if (!start.scope) {
            this.changed();
            return;
        } // No search, download or notification outside Steam Community media.
        this.busy = true;
        try {
            const { selected, detail } = await findArtwork(start.scope);
            this.searchDiagnostic = detail;
            this.changed();
            if (this.disposed)
                return;
            // Opening the Decky menu after a valid press must not cancel the save.
            // A genuine change of route or image still invalidates the result.
            if (getMediaContext(true).scope?.key !== start.scope.key) {
                this.contextDiagnostic = "Последнее нажатие: страница сменилась во время поиска";
                this.changed();
                return;
            }
            if (!selected) {
                this.contextDiagnostic = "Последнее нажатие: " + start.detail + " · " + detail + " · большая картинка не найдена";
                this.changed();
                return; // A gallery without an open large image is also silent.
            }
            try {
                await this.performSave(selected);
            }
            catch (error) {
                if (!this.disposed) {
                    const msg = "Ошибка сохранения: " + String(error);
                    this.update(msg);
                }
            }
        }
        catch (error) {
            if (!this.disposed && getMediaContext(true).scope?.key === start.scope.key) {
                this.contextDiagnostic = "Последнее нажатие: ошибка поиска — " + String(error);
                this.changed();
            }
        }
        finally {
            this.busy = false;
            this.changed();
        }
    }
    stop() {
        this.disposed = true;
        if (this.retry !== undefined)
            clearTimeout(this.retry);
        this.detector.reset();
        if (this.rawPoll !== undefined)
            clearInterval(this.rawPoll);
        if (this.rawEvent)
            try {
                removeEventListener("artwork_hotkey", this.rawEvent);
            }
            catch { }
        if (this.screenEvent)
            try {
                removeEventListener("artwork_screen_result", this.screenEvent);
            }
            catch { }
        void configureRaw("off", "off").catch(() => { });
        window.removeEventListener("blur", this.reset);
        try {
            this.unregister?.();
        }
        catch { }
        this.listeners.clear();
    }
}

function Content({ service }) {
    const [, refresh] = SP_REACT.useState(0);
    SP_REACT.useEffect(() => service.subscribe(() => refresh(n => n + 1)), [service]);
    const [selected, setSelected] = SP_REACT.useState(null);
    const [searching, setSearching] = SP_REACT.useState(false);
    const [finding, setFinding] = SP_REACT.useState("Открой большую иллюстрацию Steam, затем найди её.");
    const lastPress = SP_REACT.useRef(0);
    async function search() {
        if (searching || service.busy)
            return;
        setSearching(true);
        setSelected(null);
        setFinding("Поиск...");
        try {
            const { selected: art, detail } = await findArtwork();
            if (!art) {
                setFinding("Большая картинка не определена. Открой её полностью и повтори поиск.\n" + detail);
                return;
            }
            setSelected(art);
            setFinding("Найдена большая картинка.\n" + detail);
        }
        catch (e) {
            setFinding("Ошибка поиска: " + String(e));
        }
        finally {
            setSearching(false);
        }
    }
    function save() {
        const now = Date.now();
        if (!selected || service.busy || now - lastPress.current < 500)
            return;
        lastPress.current = now;
        void service.saveSelected(selected);
    }
    return SP_REACT.createElement("div", { "data-artwork-saver": "true" },
        SP_REACT.createElement(DFL.PanelSection, { title: "\u0413\u043E\u0440\u044F\u0447\u0430\u044F \u043A\u043B\u0430\u0432\u0438\u0448\u0430" },
            SP_REACT.createElement(DFL.PanelSectionRow, null,
                SP_REACT.createElement(DFL.DropdownItem, { label: "\u041A\u043E\u043C\u0431\u0438\u043D\u0430\u0446\u0438\u044F", rgOptions: [
                        { data: "triple_l5", label: "L5 × 3 (тройное нажатие)" },
                        { data: "double_l5", label: "L5 × 2 (двойное нажатие)" },
                        { data: "steam_r4", label: "STEAM + R4" },
                        { data: "rear", label: "L5 + R5 (нижние задние кнопки)" },
                        { data: "sticks", label: "L3 + R3 (нажатие стиков)" },
                        { data: "off", label: "Выключено" }
                    ], selectedOption: service.choice, onChange: (option) => service.select(option.data) })),
            SP_REACT.createElement(DFL.PanelSectionRow, null,
                SP_REACT.createElement("div", { style: { fontSize: 13, whiteSpace: "pre-wrap", overflowWrap: "anywhere" } },
                    service.choice !== "off" && SP_REACT.createElement("div", { style: { fontWeight: 600, marginBottom: 6 } },
                        "\u041E\u0442\u043A\u0440\u043E\u0439 \u0441\u043A\u0440\u0438\u043D\u0448\u043E\u0442 \u0438\u043B\u0438 \u0438\u043B\u043B\u044E\u0441\u0442\u0440\u0430\u0446\u0438\u044E Steam, \u0437\u0430\u043A\u0440\u043E\u0439 Decky \u0438 ",
                        service.choice === "triple_l5" ? SP_REACT.createElement(SP_REACT.Fragment, null, "\u0431\u044B\u0441\u0442\u0440\u043E \u043D\u0430\u0436\u043C\u0438 L5 \u0442\u0440\u0438 \u0440\u0430\u0437\u0430, \u043D\u0435 \u0443\u0434\u0435\u0440\u0436\u0438\u0432\u0430\u044F \u043A\u043D\u043E\u043F\u043A\u0443.") : service.choice === "double_l5" ? SP_REACT.createElement(SP_REACT.Fragment, null, "\u0431\u044B\u0441\u0442\u0440\u043E \u043D\u0430\u0436\u043C\u0438 L5 \u0434\u0432\u0430 \u0440\u0430\u0437\u0430, \u043D\u0435 \u0443\u0434\u0435\u0440\u0436\u0438\u0432\u0430\u044F \u043A\u043D\u043E\u043F\u043A\u0443.") : service.choice === "steam_r4" ? SP_REACT.createElement(SP_REACT.Fragment, null, "\u0443\u0434\u0435\u0440\u0436\u0438\u0432\u0430\u0439 STEAM, \u043D\u0430\u0436\u043C\u0438 R4 \u043D\u0430 0,2 \u0441\u0435\u043A\u0443\u043D\u0434\u044B \u0438 \u043E\u0442\u043F\u0443\u0441\u0442\u0438 \u043E\u0431\u0435 \u043A\u043D\u043E\u043F\u043A\u0438.") : SP_REACT.createElement(SP_REACT.Fragment, null,
                            "\u0443\u0434\u0435\u0440\u0436\u0438\u0432\u0430\u0439 ",
                            LABELS[service.choice],
                            " \u043F\u043E\u043B\u0441\u0435\u043A\u0443\u043D\u0434\u044B.")),
                    service.inputStatus)),
            SP_REACT.createElement(DFL.PanelSectionRow, null,
                SP_REACT.createElement("div", { style: { fontSize: 12, whiteSpace: "pre-wrap", overflowWrap: "anywhere", opacity: 0.85 } }, "\u041A\u043E\u043C\u0431\u0438\u043D\u0430\u0446\u0438\u044F \u0440\u0430\u0431\u043E\u0442\u0430\u0435\u0442 \u0442\u043E\u043B\u044C\u043A\u043E \u0432 \u0440\u0430\u0437\u0434\u0435\u043B\u0435 \u0438\u0437\u043E\u0431\u0440\u0430\u0436\u0435\u043D\u0438\u0439 Steam. \u0412 \u0434\u0440\u0443\u0433\u0438\u0445 \u0440\u0430\u0437\u0434\u0435\u043B\u0430\u0445 \u0438 \u043F\u0440\u0438 \u0437\u0430\u043F\u0443\u0449\u0435\u043D\u043D\u043E\u0439 \u0438\u0433\u0440\u0435 \u0441\u043E\u0445\u0440\u0430\u043D\u0435\u043D\u0438\u0435 \u0432\u044B\u043A\u043B\u044E\u0447\u0435\u043D\u043E.")),
            SP_REACT.createElement(DFL.PanelSectionRow, null,
                SP_REACT.createElement("div", { style: { fontSize: 13, whiteSpace: "pre-wrap", overflowWrap: "anywhere" } }, service.status)),
            SP_REACT.createElement(DFL.PanelSectionRow, null,
                SP_REACT.createElement("div", { style: { fontSize: 12, opacity: 0.8, overflowWrap: "anywhere" } }, service.contextDiagnostic)),
            service.searchDiagnostic && SP_REACT.createElement(DFL.PanelSectionRow, null,
                SP_REACT.createElement("div", { style: { fontSize: 12, opacity: 0.8, overflowWrap: "anywhere" } },
                    "\u041F\u043E\u0438\u0441\u043A: ",
                    service.searchDiagnostic))),
        SP_REACT.createElement(DFL.PanelSection, { title: "\u0421\u043E\u0445\u0440\u0430\u043D\u0435\u043D\u0438\u0435" },
            SP_REACT.createElement(DFL.PanelSectionRow, null,
                SP_REACT.createElement(DFL.ButtonItem, { disabled: searching || service.busy, onClick: () => void search() }, "\u041D\u0430\u0439\u0442\u0438 \u0431\u043E\u043B\u044C\u0448\u0443\u044E \u0444\u043E\u0442\u043E\u0433\u0440\u0430\u0444\u0438\u044E")),
            SP_REACT.createElement(DFL.PanelSectionRow, null,
                SP_REACT.createElement("div", { style: { fontSize: 13 } }, finding)),
            selected && SP_REACT.createElement(SP_REACT.Fragment, null,
                SP_REACT.createElement(DFL.PanelSectionRow, null,
                    SP_REACT.createElement(DFL.Focusable, { role: "button", tabIndex: 0, "aria-disabled": service.busy, onClick: save, onActivate: save, onOKButton: save, onButtonDown: (event) => { if (event.detail.button === DFL.GamepadButton.OK)
                            save(); }, style: { padding: "14px 12px", background: service.busy ? "#364451" : "#1d6b92", borderRadius: 6, fontWeight: 700, textAlign: "center" } }, service.busy ? "Скачивание…" : "Скачать большую фотографию")),
                SP_REACT.createElement(DFL.PanelSectionRow, null,
                    SP_REACT.createElement("div", null,
                        SP_REACT.createElement("img", { src: selected.preview, alt: "\u0418\u043B\u043B\u044E\u0441\u0442\u0440\u0430\u0446\u0438\u044F Steam", style: { width: "100%", maxHeight: 180, objectFit: "contain", background: "#10151d", borderRadius: 6 } }),
                        selected.title && SP_REACT.createElement("div", null, selected.title),
                        selected.width > 0 && SP_REACT.createElement("div", { style: { fontSize: 12, opacity: 0.75 } },
                            selected.width,
                            " \u00D7 ",
                            selected.height,
                            " (\u043F\u0440\u0435\u0434\u043F\u0440\u043E\u0441\u043C\u043E\u0442\u0440)")))),
            SP_REACT.createElement(DFL.PanelSectionRow, null,
                SP_REACT.createElement("div", { style: { fontSize: 13, whiteSpace: "pre-wrap", overflowWrap: "anywhere" } }, service.status))),
        SP_REACT.createElement(DFL.PanelSection, { title: "\u0421\u043A\u0440\u0438\u043D\u0448\u043E\u0442 \u044D\u043A\u0440\u0430\u043D\u0430" },
            SP_REACT.createElement(DFL.PanelSectionRow, null,
                SP_REACT.createElement(DFL.DropdownItem, { label: "\u041A\u043E\u043C\u0431\u0438\u043D\u0430\u0446\u0438\u044F", rgOptions: [
                        { data: "triple_r5", label: "R5 × 3 (тройное нажатие)" },
                        { data: "double_r5", label: "R5 × 2 (двойное нажатие)" },
                        { data: "steam_l4", label: SCREEN_LABELS.steam_l4 },
                        { data: "screen", label: SCREEN_LABELS.screen },
                        { data: "off", label: SCREEN_LABELS.off }
                    ], selectedOption: service.screenChoice, onChange: (option) => service.selectScreen(option.data) })),
            SP_REACT.createElement(DFL.PanelSectionRow, null,
                SP_REACT.createElement("div", { style: { fontSize: 13, whiteSpace: "pre-wrap", overflowWrap: "anywhere" } },
                    service.screenChoice === "triple_r5" ? "Быстро нажми R5 три раза, не удерживая кнопку." : service.screenChoice === "double_r5" ? "Быстро нажми R5 два раза, не удерживая кнопку." : service.screenChoice === "steam_l4" ? "Удерживай STEAM, нажми L4 на 0,2 секунды и отпусти обе кнопки." : service.screenChoice === "screen" ? "Удерживай L4 + R4 полсекунды." : "",
                    "\n",
                    service.screenInput)),
            SP_REACT.createElement(DFL.PanelSectionRow, null,
                SP_REACT.createElement(DFL.ButtonItem, { disabled: service.screenBusy, onClick: () => void service.manualScreen() }, service.screenBusy ? "Ожидание…" : "Сделать скриншот")),
            SP_REACT.createElement(DFL.PanelSectionRow, null,
                SP_REACT.createElement("div", { style: { fontSize: 13, whiteSpace: "pre-wrap", overflowWrap: "anywhere" } },
                    service.screenStatus,
                    "\n",
                    "/home/deck/Pictures/Steam Screenshots"))),
        SP_REACT.createElement(DFL.PanelSection, { title: "\u041F\u0430\u043F\u043A\u0438" },
            SP_REACT.createElement(DFL.PanelSectionRow, null,
                SP_REACT.createElement("div", { style: { fontSize: 13, whiteSpace: "pre-wrap", overflowWrap: "anywhere" } }, service.folderStatus)),
            SP_REACT.createElement(DFL.PanelSectionRow, null,
                SP_REACT.createElement(DFL.ButtonItem, { onClick: () => void service.checkFolder(true) }, "\u041F\u0440\u043E\u0432\u0435\u0440\u0438\u0442\u044C \u043E\u0431\u0435 \u043F\u0430\u043F\u043A\u0438"))));
}
// Single-colour Steam-style picture glyph; inherits the menu's foreground.
function PictureIcon({ size = 20 }) {
    return SP_REACT.createElement("svg", { "aria-hidden": "true", width: size, height: size, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", strokeWidth: "2", strokeLinecap: "round", strokeLinejoin: "round" },
        SP_REACT.createElement("rect", { x: "3", y: "4", width: "18", height: "16", rx: "2" }),
        SP_REACT.createElement("path", { d: "m3 16 6-6 4 4 3-3 5 5" }),
        SP_REACT.createElement("circle", { cx: "16.5", cy: "8", r: "1", fill: "currentColor", stroke: "none" }));
}
var index = definePlugin(() => {
    const service = new HotkeyService();
    return { name: "Steam Artwork Saver", titleView: SP_REACT.createElement("div", { style: { display: "flex", alignItems: "center", gap: 8 } },
            SP_REACT.createElement(PictureIcon, { size: 18 }),
            SP_REACT.createElement("span", null, "Steam Artwork Saver")), content: SP_REACT.createElement(Content, { service: service }), icon: SP_REACT.createElement(PictureIcon, null), onDismount() { service.stop(); } };
});

export { index as default };
//# sourceMappingURL=index.js.map
