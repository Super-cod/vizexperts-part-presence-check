"""Present / absent part detection: real photo vs CAD render + stencil mask.

Pipeline
  1. Align the CAD view (and its mask) to the real photo with a homography
     (ECC on gradient images, coarse-to-fine).
  2. For every part in the JSON, take its mask region (dilated a little to
     tolerate residual misalignment) and compare it with a ring around it:
       - texture : gradient energy inside the region vs the parent surface
       - contrast: colour / brightness difference inside vs ring
     A fastener that is mounted changes the local appearance of the
     surface a lot. A missing one leaves a bare hole or flat surface.
  3. Parts with (almost) no pixels in the CAD view are reported as
     NOT_VISIBLE, we cannot judge them from this camera angle.
"""
import json
import cv2
import numpy as np

MIN_PIXELS = 150  # smaller regions cannot be judged reliably


def load_pair(real_path, cad_path, mask_path, json_path):
    real = cv2.imread(real_path, cv2.IMREAD_COLOR)
    cad = cv2.imread(cad_path, cv2.IMREAD_UNCHANGED)
    if cad.shape[2] == 4:  # drop alpha, keep black background
        a = cad[..., 3:4] / 255.0
        cad = (cad[..., :3] * a).astype(np.uint8)
    mask = cv2.imread(mask_path, cv2.IMREAD_UNCHANGED)
    mask = mask.max(axis=2) if mask.ndim == 3 else mask  # id sits in one colour channel
    meta = json.load(open(json_path))
    parts = list(meta.values())[0] if isinstance(meta, dict) else meta
    if isinstance(parts, dict):
        parts = [{"Name": k, "StencilValue": v} for k, v in parts.items()]
    h, w = real.shape[:2]
    if cad.shape[:2] != (h, w):
        cad = cv2.resize(cad, (w, h), interpolation=cv2.INTER_AREA)
        mask = cv2.resize(mask, (w, h), interpolation=cv2.INTER_NEAREST)
    return real, cad, mask, parts


def _grad(img, scale):
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    g = cv2.resize(g, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    g = cv2.GaussianBlur(g, (0, 0), 2).astype(np.float32)
    gx = cv2.Sobel(g, cv2.CV_32F, 1, 0)
    gy = cv2.Sobel(g, cv2.CV_32F, 0, 1)
    m = cv2.magnitude(gx, gy)
    return m / (m.max() + 1e-6)


def align(real, cad, mask):
    """Warp CAD + mask onto the real photo. Returns warped cad, mask, H."""
    h, w = real.shape[:2]
    H = np.eye(3, dtype=np.float32)
    for scale in (0.1, 0.2, 0.35):
        a, b = _grad(real, scale), _grad(cad, scale)
        S = np.diag([scale, scale, 1]).astype(np.float32)
        Hs = S @ H @ np.linalg.inv(S)
        try:
            crit = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 200, 1e-6)
            _, Hs = cv2.findTransformECC(a, b, Hs, cv2.MOTION_HOMOGRAPHY, crit, None, 5)
            H = np.linalg.inv(S) @ Hs @ S
        except cv2.error:
            pass
    flags = cv2.WARP_INVERSE_MAP
    cad_w = cv2.warpPerspective(cad, H, (w, h), flags=cv2.INTER_LINEAR + flags)
    mask_w = cv2.warpPerspective(mask, H, (w, h), flags=cv2.INTER_NEAREST + flags)
    return cad_w, mask_w, H


def edge_map(real):
    """Canny edges of the real photo with thresholds from the image itself."""
    g = cv2.GaussianBlur(cv2.cvtColor(real, cv2.COLOR_BGR2GRAY), (0, 0), 2)
    med = float(np.median(g))
    return cv2.Canny(g, max(10, 0.1 * med), max(30, 0.35 * med))


def analyse(real, mask_w, parts, tol_frac=0.0035, present_thr=0.70, absent_thr=0.5):
    """Score = share of the part's CAD outline that lies within `tol` px of a
    real edge. A mounted part draws its outline into the photo; a missing one
    leaves a bare surface or a hole, so the outline has no edge support.
    """
    edges = edge_map(real)
    dist = cv2.distanceTransform((edges == 0).astype(np.uint8), cv2.DIST_L2, 5)
    tol = max(4.0, tol_frac * real.shape[1])
    results = []
    for p in parts:
        sid, name = p["StencilValue"], p["Name"]
        base = (mask_w == sid).astype(np.uint8)
        n = int(base.sum())
        r = {"name": name, "stencil": sid, "cad_pixels": n}
        if n < MIN_PIXELS:
            r.update(status="NOT_VISIBLE", score=None)
            results.append(r)
            continue
        outline = cv2.morphologyEx(base, cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8)) > 0
        d = dist[outline]
        score = float((d < tol).mean())
        if score >= present_thr:
            status = "PRESENT"
        elif score < absent_thr:
            status = "ABSENT"
        else:
            status = "UNCERTAIN"
        r.update(score=round(score, 3), median_edge_dist_px=round(float(np.median(d)), 1),
                 status=status)
        results.append(r)
    return results
