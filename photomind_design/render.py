"""One CPU drawing path for the PhotoMind layer, standalone SVG and multi-page PDF."""

import skia
from PIL import Image

from .typography import default_font, font_hash, fonts, outlines

__all__ = ["default_font", "font_hash", "fonts", "pdf", "raster", "svg"]


def _place(canvas, node, asset):
    if not asset:
        raise ValueError("Image object needs an embedded asset")
    # Inputs have already been normalized and size checked at import. Keep
    # Skia's native pixel order so scaled photos use its fast sampling path.
    image = skia.Image.MakeFromEncoded(asset)
    if image is None:
        raise ValueError("Invalid image asset")
    _, _, w, h = node["box"]
    fit = node.get("fit", "cover")
    if fit == "stretch":
        dw, dh = w, h
    else:
        scale = (max if fit == "cover" else min)(w / image.width(), h / image.height())
        dw, dh = image.width() * scale, image.height() * scale
    fx, fy = node.get("focus", (0.5, 0.5))
    dest = skia.Rect.MakeXYWH((w - dw) * fx, (h - dh) * fy, dw, dh)
    canvas.drawImageRect(image, dest, skia.SamplingOptions(skia.FilterMode.kLinear))


def _path(commands):
    path = skia.Path()
    verbs = {
        "M": path.moveTo,
        "L": path.lineTo,
        "Q": path.quadTo,
        "C": path.cubicTo,
        "Z": path.close,
    }
    for verb, *coords in commands:
        verbs[verb](*coords)
    return path


def _paint(color, stroke=0):
    paint = skia.Paint(AntiAlias=True, Color=0xFF000000 | int(color[1:], 16))
    if stroke:
        paint.setStyle(skia.Paint.kStroke_Style)
        paint.setStrokeWidth(stroke)
        paint.setStrokeJoin(skia.Paint.kRound_Join)
    return paint


def _draw(canvas, node, asset):
    kind = node["type"]
    if kind == "image":
        _place(canvas, node, asset)
        return []
    fill = node.get("fill", "#000000")
    paints = [] if fill == "none" else [_paint(fill)]
    stroke = node.get("stroke", "none")
    width = node.get("stroke_width", 1) if stroke != "none" else 0
    if width:
        paints.append(_paint(stroke, width))
    _, _, w, h = node["box"]
    issues = []
    if kind == "text":
        paths, issues = outlines(node, width / 2)
    elif kind == "path":
        paths = [_path(node["commands"])]
    elif kind in ("rect", "ellipse"):
        rect = skia.Rect.MakeXYWH(width / 2, width / 2, w - width, h - width)
        radius = node.get("radius", 0)
        for paint in paints:
            if kind == "ellipse":
                canvas.drawOval(rect, paint)
            elif radius:
                canvas.drawRoundRect(rect, radius, radius, paint)
            else:
                canvas.drawRect(rect, paint)
        return []
    else:
        raise ValueError(f"Unknown node type: {kind}")
    for path in paths:
        for paint in paints:
            canvas.drawPath(path, paint)
    return issues


def raster(node, asset=None):
    """Render only the local box. Overflow is checked before clipping to this box."""
    _, _, w, h = node["box"]
    surface = skia.Surface(w, h)
    canvas = surface.getCanvas()
    canvas.clear(skia.ColorTRANSPARENT)
    issues = _draw(canvas, node, asset)
    snapshot = surface.makeImageSnapshot()
    # Full-bleed photos and backgrounds need no per-pixel unpremultiplication.
    if node["type"] in ("image", "rect"):
        pixels = snapshot.toarray(
            colorType=skia.kRGBA_8888_ColorType, alphaType=skia.kPremul_AlphaType
        )
        if (pixels[:, :, 3] == 255).all():
            return Image.fromarray(pixels), issues
        del pixels
    pixels = snapshot.toarray(colorType=skia.kRGBA_8888_ColorType)
    return Image.fromarray(pixels), issues


def _page(canvas, nodes, get_asset):
    for node in nodes:
        x, y, w, h = node["box"]
        canvas.save()
        try:
            canvas.translate(x, y)
            canvas.clipRect(skia.Rect.MakeWH(w, h))
            asset = get_asset(node["asset"]) if node["type"] == "image" else None
            _draw(canvas, node, asset)
        finally:
            canvas.restore()


def svg(nodes, size, get_asset):
    """Self-contained SVG. Text is outlined and placed images are embedded PNGs."""
    stream = skia.DynamicMemoryWStream()
    canvas = skia.SVGCanvas.Make(skia.Rect.MakeWH(*size), stream)
    try:
        _page(canvas, nodes, get_asset)
    finally:
        # The Skia SVG canvas writes its closing tags on destruction.
        del canvas
    view = f'<svg viewBox="0 0 {size[0]} {size[1]}" '.encode()
    return bytes(stream.detachAsData()).replace(b"<svg ", view, 1)


def pdf(pages, ppi, get_asset):
    """Use PDF points and preserve each artboard's physical dimensions."""
    stream = skia.DynamicMemoryWStream()
    document = skia.PDF.MakeDocument(stream)
    scale = 72 / ppi
    try:
        for nodes, (w, h) in pages:
            canvas = document.beginPage(w * scale, h * scale)
            canvas.scale(scale, scale)
            _page(canvas, nodes, get_asset)
            document.endPage()
    finally:
        document.close()
    return bytes(stream.detachAsData())
