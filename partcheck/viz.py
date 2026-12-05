"""Drawing: present / absent overlays on the real photo and the CAD render."""
import cv2
import numpy as np

GREEN, RED, AMBER = (60, 200, 60), (40, 40, 230), (0, 190, 255)
FONT = cv2.FONT_HERSHEY_SIMPLEX


def short(name, n=18):
    return name if len(name) <= n else name[:8] + ".." + name[-6:]


def _plural(n, word):
    return f"{n} {word}" + ("" if n == 1 else "s")


def _groups(results, status):
    """One entry per fastener: (label, [stencil ids])."""
    g = {}
    for r in results:
        if r["status"] == status:
            g.setdefault(r.get("fastener", r["name"]), []).append(r["stencil"])
    return [(short(k) + (f" +{len(v) - 1}" if len(v) > 1 else ""), v) for k, v in g.items()]


def _label(img, text, x, y, color, scale, taken):
    """Text on a dark box, kept inside the image and moved off labels
    already placed (taken: list of boxes)."""
    th = max(1, int(round(scale * 2)))
    (tw, tht), base = cv2.getTextSize(text, FONT, scale, th)
    pad = max(3, th * 2)
    step = tht + base + 2 * pad + 2
    x = int(min(max(x, pad), img.shape[1] - tw - pad))
    y0 = y
    for k in (0, 1, -1, 2, -2, 3, -3):
        y = int(min(max(y0 + k * step, tht + pad), img.shape[0] - base - pad))
        box = (x - pad, y - tht - pad, x + tw + pad, y + base + pad)
        if not any(box[0] < b[2] and b[0] < box[2] and box[1] < b[3] and b[1] < box[3]
                   for b in taken):
            break
    taken.append(box)
    cv2.rectangle(img, (x - pad, y - tht - pad), (x + tw + pad, y + base + pad), (20, 20, 20), -1)
    cv2.putText(img, text, (x, y), FONT, scale, color, th, cv2.LINE_AA)


def _overlay(img, mask_w, results, status, color, fill=True):
    out = img.copy()
    groups = _groups(results, status)
    if fill:
        layer = img.copy()
        for _, ids in groups:
            layer[np.isin(mask_w, ids)] = color
        out = cv2.addWeighted(layer, 0.55, out, 0.45, 0)
    lw = max(2, img.shape[1] // 500)
    scale = img.shape[1] / 1600
    taken, spots = [], []
    for text, ids in groups:  # outlines first, so no outline is drawn over a label
        m = np.isin(mask_w, ids).astype(np.uint8)
        cnts, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        cv2.drawContours(out, cnts, -1, color, lw)
        ys, xs = np.nonzero(m)
        if len(xs):
            r = int(np.sqrt(len(xs) / np.pi))
            cx, cy = xs.mean(), ys.mean()
            taken.append((cx - r, cy - r, cx + r, cy + r))  # keep labels off the parts
            spots.append((text, cx + r + lw * 2, cy))
    for text, x, y in spots:
        _label(out, text, x, y, color, scale, taken)
    return out


def _tile(img, title, width=800):
    s = width / img.shape[1]
    t = cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    bar = np.full((40, width, 3), 30, np.uint8)
    cv2.putText(bar, title, (10, 28), FONT, 0.8, (255, 255, 255), 2, cv2.LINE_AA)
    return np.vstack([bar, t])


def _footer(results, width):
    def names(st):
        return [r["name"] for r in results if r["status"] == st]
    nfast = lambda st: len({r.get("fastener", r["name"]) for r in results if r["status"] == st})
    lines = [(f"PRESENT: {_plural(nfast('PRESENT'), 'fastener')}"
              f" ({_plural(len(names('PRESENT')), 'part')})", GREEN),
             (f"ABSENT: {_plural(nfast('ABSENT'), 'fastener')}"
              f" ({_plural(len(names('ABSENT')), 'part')})"
              + (": " + ", ".join(names("ABSENT")) if names("ABSENT") else ""), RED)]
    if names("UNCERTAIN"):
        lines.append(("UNCERTAIN: " + ", ".join(names("UNCERTAIN")), AMBER))
    lines.append((f"Not judged from this view: {len(names('NOT_JUDGED'))} structural/hidden,"
                  f" {len(names('NOT_VISIBLE'))} not visible.  Label '+n' = n more parts"
                  " (washers, nuts) under the same head; full list in the JSON", (200, 200, 200)))
    # wrap long lines
    wrapped, maxc = [], width // 11
    for text, col in lines:
        while len(text) > maxc:
            cut = text.rfind(", ", 0, maxc)
            cut = maxc if cut < 0 else cut + 1
            wrapped.append((text[:cut], col))
            text = "    " + text[cut:].lstrip()
        wrapped.append((text, col))
    f = np.full((14 + 30 * len(wrapped), width, 3), 30, np.uint8)
    for i, (text, col) in enumerate(wrapped):
        cv2.putText(f, text, (10, 32 + 30 * i), FONT, 0.7, col, 2, cv2.LINE_AA)
    return f


def render(real, cad_w, mask_w, results, out_prefix):
    """Writes <prefix>_present_real.jpg, <prefix>_absent_real.jpg and a
    2x2 summary <prefix>_panel.jpg."""
    present_real = _overlay(real, mask_w, results, "PRESENT", GREEN)
    present_cad = _overlay(cad_w, mask_w, results, "PRESENT", GREEN)
    # on the photo the missing part is only outlined, so the empty spot stays visible
    absent_real = _overlay(real, mask_w, results, "ABSENT", RED, fill=False)
    absent_cad = _overlay(cad_w, mask_w, results, "ABSENT", RED)
    if any(r["status"] == "UNCERTAIN" for r in results):
        absent_real = _overlay(absent_real, mask_w, results, "UNCERTAIN", AMBER, fill=False)
        absent_cad = _overlay(absent_cad, mask_w, results, "UNCERTAIN", AMBER)
    if not any(r["status"] == "ABSENT" for r in results):
        for img in (absent_real, absent_cad):
            _label(img, "No absent parts", img.shape[1] * 0.05, img.shape[0] * 0.08,
                   GREEN, img.shape[1] / 900, [])
    q = [cv2.IMWRITE_JPEG_QUALITY, 90]
    cv2.imwrite(out_prefix + "_present_real.jpg", _tile(present_real, "Parts PRESENT", 1600)[40:], q)
    cv2.imwrite(out_prefix + "_absent_real.jpg", _tile(absent_real, "Parts ABSENT", 1600)[40:], q)
    top = np.hstack([_tile(present_real, "REAL photo: parts PRESENT"),
                     _tile(present_cad, "CAD: parts PRESENT in the photo")])
    bot = np.hstack([_tile(absent_real, "REAL photo: parts ABSENT (expected position)"),
                     _tile(absent_cad, "CAD: parts ABSENT in the photo")])
    sep = np.full((4, top.shape[1], 3), 80, np.uint8)
    panel = np.vstack([top, sep, bot, _footer(results, top.shape[1])])
    cv2.imwrite(out_prefix + "_panel.jpg", panel, q)
