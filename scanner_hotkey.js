(()=>{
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

return scanArtwork(false,true);
})()
