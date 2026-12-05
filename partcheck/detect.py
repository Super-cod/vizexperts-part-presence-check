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
    mask = clean_mask(mask)
    meta = json.load(open(json_path))
    parts = list(meta.values())[0] if isinstance(meta, dict) else meta
    if isinstance(parts, dict):
        parts = [{"Name": k, "StencilValue": v} for k, v in parts.items()]
    h, w = real.shape[:2]
    if cad.shape[:2] != (h, w):
        cad = cv2.resize(cad, (w, h), interpolation=cv2.INTER_AREA)
        mask = cv2.resize(mask, (w, h), interpolation=cv2.INTER_NEAREST)
    return real, cad, mask, parts


def clean_mask(mask):
    """Drop anti-aliasing fringe from the stencil mask.

    The renderer blends ids along part borders, so a 1-2 px ring between
    part 31 and part 2 gets value ~16, which is the id of a different part.
    Those rings have no pixel whose 3x3 neighbourhood is all one id. Keep only
    the connected pieces of each id that contain such an interior pixel; the
    rest becomes background (0).
    """
    k = np.ones((3, 3), np.uint8)
    interior = (cv2.erode(mask, k) == mask) & (cv2.dilate(mask, k) == mask)
    out = np.zeros_like(mask)
    for v in np.unique(mask):
        if v == 0:
            continue
        m = (mask == v).astype(np.uint8)
        _, cc = cv2.connectedComponents(m, connectivity=8)
        keep = np.unique(cc[interior & (m > 0)])
        out[np.isin(cc, keep[keep > 0])] = v
    return out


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


# ---------------------------------------------------------------------------
# Fastener-level judgement (used by run.py)
#
# A bolt is drawn as several CAD parts (head/nut, washer, small nuts) stacked at
# one position. Many of them are hidden under the head or behind the plate, so
# scoring each part on its own gives false "absent" verdicts. Instead:
#   1. every bolt / hex-nut part with a visible head is a "seed" = one fastener
#   2. all other small parts within the seed's radius belong to that fastener
#   3. the fastener is judged once, and its parts inherit the verdict
#   4. big structural parts (box, plate, cover) and small parts that belong to
#      no visible fastener are NOT_JUDGED, they cannot be seen reliably.
# ---------------------------------------------------------------------------
SEED_MIN_PIXELS = 1500


def _contrast(lab, ins, ring, shift_r, step):
    """Best colour difference between the part region and the ring around it
    over small shifts (absorbs residual misalignment)."""
    h, w = lab.shape[:2]
    ys, xs = np.nonzero(ins)
    yr, xr = np.nonzero(ring)
    best = 0.0
    for dy in range(-shift_r, shift_r + 1, step):
        for dx in range(-shift_r, shift_r + 1, step):
            a = lab[np.clip(ys + dy, 0, h - 1), np.clip(xs + dx, 0, w - 1)].mean(0)
            b = lab[np.clip(yr + dy, 0, h - 1), np.clip(xr + dx, 0, w - 1)].mean(0)
            best = max(best, float(np.linalg.norm(a - b)))
    return best


def analyse_fasteners(real, mask_w, parts, present_edge=0.5, absent_edge=0.25,
                      present_contrast=20.0, absent_contrast=10.0):
    h, w = real.shape[:2]
    lab = cv2.cvtColor(real, cv2.COLOR_BGR2LAB).astype(np.float32)
    edges = edge_map(real)
    dist = cv2.distanceTransform((edges == 0).astype(np.uint8), cv2.DIST_L2, 5)
    tol = max(4.0, 0.0035 * w)

    info = {}
    for p in parts:
        m = mask_w == p["StencilValue"]
        n = int(m.sum())
        if n:
            ys, xs = np.nonzero(m)
            info[p["StencilValue"]] = dict(p=p, n=n, c=(xs.mean(), ys.mean()), m=m)
    biggest = max((v["n"] for v in info.values()), default=0)

    def is_seed(v):
        nm = v["p"]["Name"].lower()
        return (v["n"] >= SEED_MIN_PIXELS and v["n"] < 0.2 * biggest
                and ("bolt" in nm or "hex" in nm))

    seeds = {sid: v for sid, v in info.items() if is_seed(v)}
    verdict = {}
    for sid, v in seeds.items():
        m8 = v["m"].astype(np.uint8)
        k = int(np.sqrt(v["n"]) * 0.25) | 1
        e = cv2.getStructuringElement
        ring = ((cv2.dilate(m8, e(cv2.MORPH_ELLIPSE, (2 * k + 41, 2 * k + 41))) > 0)
                & (cv2.dilate(m8, e(cv2.MORPH_ELLIPSE, (2 * k + 1, 2 * k + 1))) == 0)
                & (mask_w > 0))
        ins = cv2.erode(m8, np.ones((5, 5), np.uint8)) > 0
        if ins.sum() < 30:
            ins = v["m"]
        if not ring.any():
            continue
        contrast = _contrast(lab, ins, ring, int(0.02 * w), max(2, int(0.005 * w)))
        outline = cv2.morphologyEx(m8, cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8)) > 0
        edge = float((dist[outline] < tol).mean())
        # Edge support goes first: an empty hole also differs in colour from
        # the plate, so contrast alone must not overrule a head outline that
        # has almost no edges in the photo.
        if edge < absent_edge:
            st = "ABSENT"
        elif edge >= present_edge or contrast >= present_contrast:
            st = "PRESENT"
        elif contrast < absent_contrast:
            st = "ABSENT"
        else:
            st = "UNCERTAIN"
        verdict[sid] = dict(status=st, edge=round(edge, 3), contrast=round(contrast, 1))

    results = []
    for p in parts:
        sid, name = p["StencilValue"], p["Name"]
        v = info.get(sid)
        r = {"name": name, "stencil": sid, "cad_pixels": v["n"] if v else 0}
        if v is None or v["n"] < MIN_PIXELS:
            r.update(status="NOT_VISIBLE", score=None)
        elif sid in verdict:
            r.update(fastener=name, score=verdict[sid]["edge"],
                     contrast=verdict[sid]["contrast"], status=verdict[sid]["status"])
        else:
            # attach to the nearest fastener whose head covers this position
            best, bd = None, None
            for s2, v2 in seeds.items():
                if s2 not in verdict:
                    continue
                d = np.hypot(v["c"][0] - v2["c"][0], v["c"][1] - v2["c"][1])
                if d < 0.65 * np.sqrt(v2["n"]) and (bd is None or d < bd):
                    best, bd = s2, d
            if best is not None and v["n"] < 0.2 * biggest:
                vv = verdict[best]
                r.update(fastener=info[best]["p"]["Name"], score=vv["edge"],
                         contrast=vv["contrast"], status=vv["status"])
            else:
                r.update(status="NOT_JUDGED", score=None,
                         note="structural part or hidden behind/under a fastener")
        results.append(r)
    return results
