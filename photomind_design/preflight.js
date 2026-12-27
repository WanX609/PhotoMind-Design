async snapshot => {
    const elements = [...document.querySelectorAll('*')];
    const issues = new Map(), runs = [], names = new Map();
    function name(el) {
        if (el.id) return el.id.slice(0, 128);
        if (!names.has(el)) names.set(el, el.localName + "-" + (names.size + 1));
        return names.get(el);
    }
    function report(code, el, details = {}) {
        const row = {code, id: name(el), ...details};
        const key = JSON.stringify([code, row.id, row.other, row.direction]);
        const old = issues.get(key);
        // Multiple lines may cross the same edge. Keep the largest excess.
        if (old ? +row.px > +old.px : issues.size < 512) issues.set(key, row);
    }
    const px = n => String(Math.round(n * 100) / 100);
    const viewport = {left: 0, top: 0, right: innerWidth, bottom: innerHeight};
    function checkBounds(el, rect, box = viewport, x = true, y = true) {
        const code = box === viewport ? "viewport-overflow" : "overflow";
        function edge(direction, distance) {
            if (distance > 1) report(code, el, {direction, px: px(distance)});
        }
        if (x) {
            edge("left", box.left - rect.left);
            edge("right", rect.right - box.right);
        }
        if (y) {
            edge("top", box.top - rect.top);
            edge("bottom", rect.bottom - box.bottom);
        }
    }
    function insetSides(path) {
        const match = /^inset\(([-\d.%px ]+)(?: round .*)?\)$/.exec(path);
        if (!match) return null;
        const [t, r = t, b = t, l = r] = match[1].split(" ");
        return [t, r, b, l];
    }
    function legacyRect(style) {
        // The deprecated clip property only affects absolutely positioned boxes.
        if (style.clip === "auto" || !["absolute", "fixed"].includes(style.position)) return null;
        return style.clip.slice(5, -1).split(", ");
    }
    function concealed(style) {
        if (style.opacity === "0" || /\bopacity\(0%?\)/.test(style.filter)) return true;
        // Chromium serializes computed color stops as functions. Only discard a
        // single gradient when every function is a recognized zero-alpha color.
        const gradient = /^(?:repeating-)?(?:linear|radial|conic)-gradient\((.*)\)$/.exec(style.maskImage);
        if (gradient) {
            const stops = gradient[1].replace(/rgba\([^()]+, 0\)|(?:color|oklch|oklab|lab|lch)\([^()]+ \/ 0\)/g, "#");
            if (stops.includes("#") && !/[()]/.test(stops)) return true;
        }
        // Only reject clips known to have zero area, regardless of the box size.
        const rect = legacyRect(style);
        if (rect) {
            const [t, r, b, l] = rect.map(parseFloat);
            if (r <= (l || 0) || b <= (t || 0)) return true;
        }
        const clip = style.clipPath;
        if (/^(circle|ellipse)\(0(px|%)/.test(clip)) return true;
        const inset = insetSides(clip);
        if (!inset) return false;
        const [t, r, b, l] = inset;
        const closed = (a, b) => [a, b].every(v => v.endsWith("%") || v === "0px") &&
            parseFloat(a) + parseFloat(b) >= 100;
        return closed(t, b) || closed(l, r);
    }
    function visible(el, pseudo = null) {
        const style = getComputedStyle(el, pseudo);
        if (style.visibility !== "visible") return false;
        if (pseudo && (style.display === "none" || concealed(style))) return false;
        // display:contents can own a text node or pseudo but has no box to check.
        while (el && getComputedStyle(el).display === "contents") el = el.parentElement;
        if (!el?.checkVisibility({checkOpacity: true})) return false;
        for (let p = el; p; p = p.parentElement) {
            const s = getComputedStyle(p);
            if (s.display !== "contents" && concealed(s)) return false;
        }
        return true;
    }
    function textVisible(el, pseudo = null) {
        if (!visible(el, pseudo)) return false;
        const s = getComputedStyle(el, pseudo);
        const painted = color => !/^(?:rgba\(.*,\s*0\)|.*\/\s*0\)|transparent)$/.test(color);
        if (painted(s.webkitTextFillColor || s.color) || s.textShadow !== "none" ||
            (parseFloat(s.webkitTextStrokeWidth) > 0 && painted(s.webkitTextStrokeColor))) {
            return true;
        }
        // Transparent fill can reveal a gradient or solid color clipped to the glyphs.
        const clipped = style => style.backgroundClip.includes("text") &&
            (style.backgroundImage !== "none" || painted(style.backgroundColor));
        if (pseudo && clipped(s)) return true;
        for (let p = el; p; p = p.parentElement) {
            if (clipped(getComputedStyle(p))) return true;
        }
        return false;
    }

    async function checkAssets() {
        const embedded = new Map();
        function asset(el, url) {
            if (!url || url.startsWith("#")) return;
            if (!/^data:/i.test(url)) {
                report("missing-asset", el);
                return;
            }
            if (!embedded.has(url)) embedded.set(url, new Set());
            embedded.get(url).add(el);
        }
        for (const img of document.images) {
            if (!img.naturalWidth && visible(img)) report("missing-asset", img);
        }
        for (const el of document.querySelectorAll("image,link[rel~=stylesheet]")) {
            const url = el.getAttribute("href") || el.getAttribute("xlink:href");
            if (!url) continue;
            if (el.localName === "link") report("missing-asset", el);
            else if (visible(el)) asset(el, url.trim());
        }
        for (const el of elements) {
            for (const pseudo of [null, "::before", "::after"]) {
                const style = getComputedStyle(el, pseudo);
                if (pseudo && (["normal", "none"].includes(style.content) || !visible(el, pseudo))) continue;
                if (!snapshot && pseudo && style.content !== '""') return false;
                for (const value of [style.backgroundImage, style.content, style.maskImage,
                                     style.borderImageSource]) {
                    if (!value?.includes("url(")) continue;
                    if (!pseudo && !visible(el)) break;
                    // Chromium serializes computed URLs as double-quoted CSS strings.
                    for (const [, url] of value.matchAll(/url\("((?:[^"\\]|\\.)*)"\)/gi)) {
                        asset(el, url.replace(/\\(["\\])/g, "$1"));
                    }
                }
            }
        }
        // Decode each distinct inline image once. Never assign an external URL to a probe.
        for (const [url, owners] of embedded) {
            const image = new Image();
            image.src = url;
            try {
                await image.decode();
            } catch {
                for (const el of owners) report("missing-asset", el);
            }
        }
        return true;
    }

    // Chromium clips at the padding edge. A reserved scrollbar gutter can
    // shrink clientWidth without hiding ink in the rendered PNG.
    function clipBox(p, style, pseudoBox, paint) {
        const rect = pseudoBox || p.getBoundingClientRect();
        const num = value => parseFloat(value) || 0;
        function insets(axis, start, end, overflow) {
            const first = num(style[`border${start}Width`]), last = num(style[`border${end}Width`]);
            const a = num(style[`padding${start}`]), b = num(style[`padding${end}`]);
            const extent = num(style[axis.toLowerCase()]);
            const size = pseudoBox ? extent + (style.boxSizing === "border-box" || !extent ?
                0 : first + last + a + b) : p["offset" + axis];
            const span = rect[end.toLowerCase()] - rect[start.toLowerCase()];
            const scale = size > 0 ? span / size : 1;
            const expand = overflow === "clip" || (paint && overflow === "visible");
            const margin = expand ? style.overflowClipMargin || "0px" : "0px";
            const extra = num(margin.split(" ").at(-1));
            const inset = (border, padding) => scale * ((margin.includes("border-box") ?
                0 : border + (margin.includes("content-box") ? padding : 0)) - extra);
            return [inset(first, a), inset(last, b)];
        }
        const [l, r] = insets("Width", "Left", "Right", style.overflowX);
        const [t, b] = insets("Height", "Top", "Bottom", style.overflowY);
        return {left: rect.left + l, right: rect.right - r, top: rect.top + t, bottom: rect.bottom - b};
    }
    // Unlike overflow, a clip-path clips the whole subtree, even descendants
    // positioned relative to a different ancestor. It also works on inline text.
    function shapeClip(p, style, pseudoBox) {
        const inset = insetSides(style.clipPath), rect = legacyRect(style);
        if (!inset && !rect) return null;
        const bounds = pseudoBox || p.getBoundingClientRect();
        function axis(start, end, size, near, far) {
            const span = end - start, scale = size ? span / size : 1;
            const length = v => parseFloat(v) * (v.endsWith("%") ? span / 100 : scale);
            let a = inset ? start + length(inset[near]) : -Infinity;
            let b = inset ? end - length(inset[far]) : Infinity;
            // rect() measures both coordinates from the same origin.
            if (rect) {
                a = Math.max(a, rect[near] === "auto" ? start : start + length(rect[near]));
                b = Math.min(b, rect[far] === "auto" ? end : start + length(rect[far]));
            }
            return [a, b];
        }
        const [left, right] = axis(bounds.left, bounds.right, !pseudoBox && p.offsetWidth, 3, 1);
        const [top, bottom] = axis(bounds.top, bounds.bottom, !pseudoBox && p.offsetHeight, 0, 2);
        return {p, clipX: true, clipY: true, box: {left, right, top, bottom}};
    }
    const clipCache = new WeakMap();
    function clipInfo(p, pseudo, pseudoBox) {
        if (!pseudo && clipCache.has(p)) return clipCache.get(p);
        const s = getComputedStyle(p, pseudo);
        const paint = /\b(paint|strict|content)\b/.test(s.contain) || s.contentVisibility === "auto";
        const fixed = paint || s.contain.includes("layout") || s.transform !== "none" ||
            s.rotate !== "none" || s.scale !== "none" || s.translate !== "none" ||
            s.perspective !== "none" || s.filter !== "none" || s.backdropFilter !== "none" ||
            /(?:^|,\s*)(transform|translate|rotate|scale|perspective|filter|backdrop-filter|contain)(?:,|$)/.test(s.willChange);
        const clipX = paint || s.overflowX !== "visible", clipY = paint || s.overflowY !== "visible";
        const nowrap = s.whiteSpace === "nowrap";
        const clip = s.display !== "inline" && s.display !== "contents" && (!pseudo || pseudoBox) &&
            (clipX || clipY || nowrap) ? {p, clipX, clipY, nowrap, box: clipBox(p, s, pseudoBox, paint)} : null;
        const shape = s.display !== "contents" && (!pseudo || pseudoBox) && shapeClip(p, s, pseudoBox);
        const info = {clip, shape, fixed, position: s.position, contents: s.display === "contents"};
        if (!pseudo) clipCache.set(p, info);
        return info;
    }
    function clipsFor(el, pseudo, pseudoBox) {
        const clips = [];
        // An out-of-flow box escapes intervening overflow clips up to its
        // containing block. A positioned ancestor alone cannot contain fixed.
        let seek = null;
        for (let p = el; p && p !== document.documentElement; ) {
            const info = clipInfo(p, pseudo, pseudoBox);
            if (info.shape) clips.push(info.shape);
            if (!info.contents && (!seek || info.fixed ||
                    (seek === "absolute" && info.position !== "static"))) {
                if (info.clip) clips.push(info.clip);
                seek = ["absolute", "fixed"].includes(info.position) ? info.position : null;
            }
            if (pseudo) pseudo = pseudoBox = null;
            else p = p.parentElement;
        }
        return clips;
    }

    // Use the same transform order as CSS. Recover the baseline from the
    // centre of the browser's line fragment, including transformed ancestors.
    function textMatrix(el, pseudo) {
        const matrix = new DOMMatrix();
        for (let p = el; p; ) {
            const s = getComputedStyle(p, pseudo);
            if (s.perspective !== "none") return null;
            const local = new DOMMatrix();
            if (s.rotate !== "none") {
                if (!s.rotate.endsWith("deg") || s.rotate.includes(" ")) return null;
                local.rotateSelf(parseFloat(s.rotate));
            }
            if (s.scale !== "none") {
                const [x, y = x] = s.scale.split(" ").map(Number);
                local.scaleSelf(x, y);
            }
            if (s.transform !== "none") local.multiplySelf(new DOMMatrix(s.transform));
            matrix.preMultiplySelf(local);
            if (pseudo) pseudo = null;
            else p = p.parentElement;
        }
        return matrix.is2D ? matrix : null;
    }
    function font(ctx, style, single = false) {
        ctx.font = style.font || [style.fontStyle, style.fontWeight, style.fontSize,
                                  style.fontFamily].join(" ");
        ctx.letterSpacing = single || style.letterSpacing === "normal" ? "0px" : style.letterSpacing;
        ctx.wordSpacing = style.wordSpacing === "normal" ? "0px" : style.wordSpacing;
        ctx.fontKerning = style.fontKerning;
    }
    const ruler = document.createElement("canvas").getContext("2d");
    // With negative tracking a fragment can have zero advance and still paint.
    // Measure grapheme pairs to retain kerning without splitting combining marks.
    let segmenter, remaining = 4096;
    function tracked(text, line, style, matrix) {
        const spacing = parseFloat(style.letterSpacing);
        if (!(spacing < 0) || !matrix?.isIdentity || !ruler || text.length > remaining ||
            style.writingMode !== "horizontal-tb" || style.direction !== "ltr") return null;
        remaining -= text.length;
        segmenter ??= new Intl.Segmenter(undefined, {granularity: "grapheme"});
        font(ruler, style, true);
        let x = line.left, previous, width;
        const parts = [];
        for (const {segment} of segmenter.segment(text)) {
            width = ruler.measureText(segment).width;
            if (previous) x += ruler.measureText(previous + segment).width - width + spacing;
            if (segment.trim()) parts.push([segment, new DOMRect(x, line.top, width, line.height)]);
            previous = segment;
        }
        // Cross-element kerning can reduce the final advance. A large mismatch
        // on a whole line (e.g. collapsed spaces) calls for normal line metrics.
        if (parts.length > 1 && Math.abs(x + width + spacing - line.right) > 1) return null;
        return parts;
    }
    function ink(text, line, style, matrix, single) {
        if (!matrix || !ruler || style.writingMode !== "horizontal-tb" ||
            style.direction !== "ltr") return {rect: line};
        font(ruler, style, single);
        const m = ruler.measureText(text);
        const w = m.width, h = m.fontBoundingBoxAscent + m.fontBoundingBoxDescent;
        const {a, b, c, d} = matrix;
        const width = (w, h) => Math.abs(a) * w + Math.abs(c) * h;
        const height = (w, h) => Math.abs(b) * w + Math.abs(d) * h;
        if (Math.abs(width(w, h) - line.width) > 1 ||
            Math.abs(height(w, h) - line.height) > 1) return {rect: line};
        const dy = m.fontBoundingBoxAscent - h / 2;
        const x = line.left + line.width / 2 - a * w / 2 + c * dy;
        const y = line.top + line.height / 2 - b * w / 2 + d * dy;
        const cx = (m.actualBoundingBoxRight - m.actualBoundingBoxLeft) / 2;
        const cy = (m.actualBoundingBoxDescent - m.actualBoundingBoxAscent) / 2;
        const midX = x + a * cx + c * cy, midY = y + b * cx + d * cy;
        const stroke = parseFloat(style.webkitTextStrokeWidth) || 0;
        const iw = m.actualBoundingBoxLeft + m.actualBoundingBoxRight + stroke;
        const ih = m.actualBoundingBoxAscent + m.actualBoundingBoxDescent + stroke;
        const rx = width(iw, ih) / 2, ry = height(iw, ih) / 2;
        const rect = {left: midX-rx, right: midX+rx, top: midY-ry, bottom: midY+ry};
        function paint(ctx, left, top) {
            ctx.setTransform(a, b, c, d, x-left, y-top);
            font(ctx, style, single);
            if (stroke) {
                ctx.lineWidth = stroke;
                ctx.strokeText(text, 0, 0);
            }
            ctx.fillText(text, 0, 0);
        }
        return {rect, paint};
    }

    // Only rasterize the small common rectangle of two candidate runs. This
    // distinguishes real shallow collisions from overhangs and negative leading.
    const tile = document.createElement("canvas");
    const mask = tile.getContext("2d", {willReadFrequently: true});
    let budget = 8_000_000;
    function intersects(one, two, left, top, right, bottom) {
        const x = Math.floor(left), y = Math.floor(top);
        const w = Math.ceil(right)-x, h = Math.ceil(bottom)-y;
        if (!mask || !one.paint || !two.paint || w*h > budget) {
            return bottom-top > .3 * Math.min(one.rect.height, two.rect.height);
        }
        budget -= w*h;
        if (tile.width !== w) tile.width = w;
        if (tile.height !== h) tile.height = h;
        function alpha(run) {
            mask.resetTransform();
            mask.clearRect(0, 0, w, h);
            run.paint(mask, x, y);
            return mask.getImageData(0, 0, w, h).data;
        }
        const a = alpha(one), b = alpha(two);
        for (let i = 3; i < a.length; i += 4) {
            if (a[i] >= 96 && b[i] >= 96) return true;
        }
        return false;
    }

    // A Range suffices for a single, unmodified text fragment. Request the
    // browser's line offsets only for wrapping, transformed or generated text.
    // Both paths feed the same clipping, ink and collision checks below.
    function simpleLayout() {
        const lines = [], range = document.createRange();
        const index = new Map(elements.map((el, i) => [el, i]));
        const walker = document.createTreeWalker(document, NodeFilter.SHOW_TEXT);
        while (walker.nextNode()) {
            const node = walker.currentNode, el = node.parentElement;
            if (!node.data.trim() || !el || el.closest("script,style,svg")) continue;
            range.selectNodeContents(node);
            const rects = range.getClientRects();
            if (!rects.length) continue;
            // Indentation and collapsed spaces can shift the first painted glyph.
            if (rects.length > 1 || /^ | $|  |[\n\r\t\f]/.test(node.data) ||
                getComputedStyle(el).textTransform !== "none") return null;
            const {x, y, width, height} = rects[0];
            lines.push([index.get(el), null, null, node.data,
                [[0, node.length, [x + scrollX, y + scrollY, width, height]]]]);
        }
        return lines;
    }
    const layout = snapshot ? JSON.parse(snapshot) : simpleLayout();
    if (!layout || !await checkAssets()) return null;
    for (const el of document.querySelectorAll("img,canvas,svg,video")) {
        if (visible(el)) checkBounds(el, el.getBoundingClientRect());
    }
    function viewportRect([x, y, width, height]) {
        return new DOMRect(x - scrollX, y - scrollY, width, height);
    }
    for (const [index, pseudo, box, text, fragments] of layout) {
        const el = elements[index];
        if (!el || !text.trim() || el.closest("script,style,svg") ||
            (pseudo && pseudo !== "::before" && pseudo !== "::after") ||
            !textVisible(el, pseudo)) continue;
        const style = getComputedStyle(el, pseudo);
        const matrix = textMatrix(el, pseudo);
        const clips = clipsFor(el, pseudo, box && viewportRect(box));
        function inspect(part, line, glyph = null) {
            const run = ink(part, glyph || line, style, matrix, !!glyph);
            let {left, right, top, bottom} = run.rect;
            for (const {p, clipX, clipY, nowrap, box} of clips) {
                if (right <= left || bottom <= top) break;
                // With visible overflow, ignore overhang beyond the line's advance.
                const content = clipX ? {left, right, top, bottom} : {
                    left: Math.max(left, line.left), right: Math.min(right, line.right), top, bottom
                };
                checkBounds(p, content, box, clipX || nowrap, clipY);
                if (clipX) {
                    left = Math.max(left, box.left);
                    right = Math.min(right, box.right);
                }
                if (clipY) {
                    top = Math.max(top, box.top);
                    bottom = Math.min(bottom, box.bottom);
                }
            }
            if (right <= left || bottom <= top) return;
            const rect = {left, right, top, bottom, height: bottom - top};
            checkBounds(el, rect);
            if (bottom > 0 && right > 0 && left < innerWidth && top < innerHeight) {
                runs.push({el, rect, paint: run.paint});
            }
        }
        for (const [start, length, bounds] of fragments) {
            const line = viewportRect(bounds);
            const part = text.slice(start, start + length);
            if (!line.height || !part.trim()) continue;
            const parts = tracked(part, line, style, matrix);
            if (parts) {
                for (const [glyph, rect] of parts) inspect(glyph, line, rect);
            } else if (line.width) inspect(part, line);
        }
    }
    let active = [];
    for (const run of runs.sort((a, b) => a.rect.top - b.rect.top)) {
        if (issues.size >= 512) break;
        const rect = run.rect;
        active = active.filter(r => r.rect.bottom > rect.top + 1);
        for (const other of active) {
            const box = other.rect;
            const left = Math.max(rect.left, box.left), right = Math.min(rect.right, box.right);
            const top = rect.top, bottom = Math.min(rect.bottom, box.bottom);
            if (right-left > 1 && bottom-top > 1 &&
                intersects(run, other, left, top, right, bottom)) {
                report("overlap", run.el, {
                    other: name(other.el), width_px: px(right-left), height_px: px(bottom-top)
                });
            }
        }
        active.push(run);
    }
    return [...issues.values()];
}
