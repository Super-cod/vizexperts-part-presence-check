import cv2
import numpy as np

GREEN, RED, GREY = (60, 200, 60), (50, 50, 230), (160, 160, 160)


def _overlay(img, mask_w, results, which, color):
    out = img.copy()
    layer = img.copy()
    for r in results:
        if r["status"] != which:
            continue
        layer[mask_w == r["stencil"]] = color
    out = cv2.addWeighted(layer, 0.6, out, 0.4, 0)
    for r in results:
        if r["status"] != which:
            continue
        ys, xs = np.nonzero(mask_w == r["stencil"])
        if len(xs) == 0:
            continue
        x, y = int(xs.mean()), int(ys.mean())
        small = len(xs) < 0.02 * img.shape[0] * img.shape[1]
        cnts, _ = cv2.findContours((mask_w == r["stencil"]).astype(np.uint8),
                                   cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        cv2.drawContours(out, cnts, -1, color, max(2, img.shape[1] // 600))
        if small:
          cv2.putText(out, r["name"], (x + 20, y), cv2.FONT_HERSHEY_SIMPLEX,
                    img.shape[1] / 2200, (255, 255, 255), max(2, img.shape[1] // 900), cv2.LINE_AA)
    return out


def _shrink(img, width=1100):
    s = width / img.shape[1]
    return cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)


def render(real, cad_w, mask_w, results, out_prefix):
    """Writes: present, absent and a 2x2 summary panel."""
    present = _overlay(real, mask_w, results, "PRESENT", GREEN)
    absent_cad = _overlay(cad_w, mask_w, results, "ABSENT", RED)
    absent_real = real.copy()
    # draw where the missing part should be on the real photo
    for r in results:
        if r["status"] == "ABSENT":
            cnts, _ = cv2.findContours((mask_w == r["stencil"]).astype(np.uint8),
                                       cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            cv2.drawContours(absent_real, cnts, -1, RED, max(3, real.shape[1] // 450))
            ys, xs = np.nonzero(mask_w == r["stencil"])
            cv2.putText(absent_real, r["name"], (int(xs.mean()) + 25, int(ys.mean())),
                        cv2.FONT_HERSHEY_SIMPLEX, real.shape[1] / 2200, RED,
                        max(2, real.shape[1] // 800), cv2.LINE_AA)
    present_cad = _overlay(cad_w, mask_w, results, "PRESENT", GREEN)
    cv2.imwrite(out_prefix + "_present_real.jpg", _shrink(present), [cv2.IMWRITE_JPEG_QUALITY, 90])
    cv2.imwrite(out_prefix + "_absent_real.jpg", _shrink(absent_real), [cv2.IMWRITE_JPEG_QUALITY, 90])
    top = np.hstack([_shrink(present, 700), _shrink(present_cad, 700)])
    bot = np.hstack([_shrink(absent_real, 700), _shrink(absent_cad, 700)])
    panel = np.vstack([top, bot])
    for txt, (x, y) in [("REAL: present parts", (10, 30)), ("CAD: present parts", (710, 30)),
                        ("REAL: absent parts (expected position)", (10, 30 + top.shape[0])),
                        ("CAD: absent parts", (710, 30 + top.shape[0]))]:
        cv2.putText(panel, txt, (x, y), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 255), 2, cv2.LINE_AA)
    cv2.imwrite(out_prefix + "_panel.jpg", panel, [cv2.IMWRITE_JPEG_QUALITY, 90])
