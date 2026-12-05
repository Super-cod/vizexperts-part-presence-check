"""Present / absent part detection: real photo vs CAD render + stencil mask.

Pipeline (see README for details)
  1. Load the inputs and drop the anti-aliased fringe from the stencil mask.
  2. Align the CAD render (and its mask) to the real photo: exhaustive
     scale + shift search, then a guarded ECC affine refinement.
  3. Group parts into fasteners (a visible bolt / nut head plus the washers
     and nuts under it) and judge each fastener once from edge support of
     its head outline and colour contrast against the plate.
  4. Parts too small in this view are NOT_VISIBLE; structural parts and
     parts hidden under no visible head are NOT_JUDGED.
"""
import json
import cv2
import numpy as np

MIN_PIXELS = 150  # smaller regions cannot be judged reliably


def _read(path, flags):
    img = cv2.imread(path, flags)
    if img is None:
        raise FileNotFoundError(f"cannot read image: {path}")
    return img


def load_pair(real_path, cad_path, mask_path, json_path):
    real = _read(real_path, cv2.IMREAD_COLOR)
    cad = _read(cad_path, cv2.IMREAD_UNCHANGED)
    if cad.ndim == 2:
        cad = cv2.cvtColor(cad, cv2.COLOR_GRAY2BGR)
    elif cad.shape[2] == 4:  # drop alpha, keep black background
        a = cad[..., 3:4] / 255.0
        cad = (cad[..., :3] * a).astype(np.uint8)
    mask = _read(mask_path, cv2.IMREAD_UNCHANGED)
    mask = mask.max(axis=2) if mask.ndim == 3 else mask  # id sits in one colour channel
    mask = clean_mask(mask)
    with open(json_path) as f:
        meta = json.load(f)
    parts = list(meta.values())[0] if isinstance(meta, dict) else meta
    if isinstance(parts, dict):
        parts = [{"Name": k, "StencilValue": v} for k, v in parts.items()]
    h, w = real.shape[:2]
    if cad.shape[:2] != (h, w):
        cad = cv2.resize(cad, (w, h), interpolation=cv2.INTER_AREA)
    if mask.shape[:2] != (h, w):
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


def _zncc(a, b):
    a = a - a.mean()
    b = b - b.mean()
    return float((a * b).sum() / (np.sqrt((a * a).sum() * (b * b).sum()) + 1e-9))


def _sane(M):
    """Reject flips, collapses and wild scales: the photo is taken roughly
    from the CAD camera, so the warp must stay close to a similarity."""
    sv = np.linalg.svd(M[:2, :2], compute_uv=False)
    return np.linalg.det(M[:2, :2]) > 0 and 0.7 < sv[1] and sv[0] < 1.4 and sv[0] / sv[1] < 1.3


def align(real, cad, mask, max_shift=0.08, scales=np.linspace(0.85, 1.15, 13)):
    """Warp CAD + mask onto the real photo. Returns warped cad, mask, H.

    H maps real-photo pixels to CAD pixels. Deterministic two-step fit on
    blurred gradient images:
      1. exhaustive search over scale (about the image centre) and shift,
         scored by normalised cross-correlation;
      2. ECC affine refinement at two resolutions, kept only when it raises
         the correlation and the warp stays sane.
    """
    h, w = real.shape[:2]
    s0 = 0.1
    A, B = _grad(real, s0), _grad(cad, s0)
    hs, ws = A.shape
    c = np.array([ws / 2.0, hs / 2.0])
    r = int(max_shift * ws)
    Ap = cv2.copyMakeBorder(A, r, r, r, r, cv2.BORDER_CONSTANT, value=0)
    best = (-2.0, None)
    for sc in scales:
        Ms = np.float32([[sc, 0, c[0] * (1 - sc)], [0, sc, c[1] * (1 - sc)]])
        Bs = cv2.warpAffine(B, Ms, (ws, hs))
        res = cv2.matchTemplate(Ap, Bs, cv2.TM_CCOEFF_NORMED)
        _, val, _, (dx, dy) = cv2.minMaxLoc(res)
        if val > best[0]:
            d = np.array([dx - r, dy - r], dtype=np.float64)
            # real x  <->  cad  c + (x - d - c) / sc
            best = (val, np.array([[1 / sc, 0, c[0] - (d[0] + c[0]) / sc],
                                   [0, 1 / sc, c[1] - (d[1] + c[1]) / sc],
                                   [0, 0, 1]]))
    M = best[1]  # in s0 coordinates

    for scale in (0.1, 0.2):
        a, b = _grad(real, scale), _grad(cad, scale)
        S = np.diag([scale / s0, scale / s0, 1.0])
        Ms = S @ M @ np.linalg.inv(S)
        flags = cv2.INTER_LINEAR + cv2.WARP_INVERSE_MAP
        cur = _zncc(a, cv2.warpAffine(b, Ms[:2].astype(np.float32), a.shape[::-1], flags=flags))
        threads = cv2.getNumThreads()
        cv2.setNumThreads(1)  # multi-threaded ECC is not bit-for-bit repeatable
        try:
            crit = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 500, 1e-9)
            _, W = cv2.findTransformECC(a, b, Ms[:2].astype(np.float32), cv2.MOTION_AFFINE,
                                        crit, None, 5)
            Wn = np.vstack([W.astype(np.float64), [0, 0, 1]])
            new = _zncc(a, cv2.warpAffine(b, W, a.shape[::-1], flags=flags))
            if new > cur and _sane(Wn):
                Ms = Wn
        except cv2.error:
            pass
        finally:
            cv2.setNumThreads(threads)
        M, s0 = Ms, scale  # M is now in this scale's pixel coordinates
    S = np.diag([1 / s0, 1 / s0, 1.0])
    H = S @ M @ np.linalg.inv(S)
    # OpenCV's ECC jitters in the last float digits; round so that the warped
    # mask (nearest neighbour) and every score are the same run after run.
    H[:2, :2] = np.round(H[:2, :2], 5)
    H[:2, 2] = np.round(H[:2, 2], 2)
    H = H.astype(np.float32)
    flags = cv2.WARP_INVERSE_MAP
    cad_w = cv2.warpPerspective(cad, H, (w, h), flags=cv2.INTER_LINEAR + flags)
    mask_w = cv2.warpPerspective(mask, H, (w, h), flags=cv2.INTER_NEAREST + flags)
    return cad_w, mask_w, H


def edge_map(real):
    """Canny edges of the real photo with thresholds from the image itself."""
    g = cv2.GaussianBlur(cv2.cvtColor(real, cv2.COLOR_BGR2GRAY), (0, 0), 2)
    med = float(np.median(g))
    return cv2.Canny(g, max(10, 0.1 * med), max(30, 0.35 * med))


# ---------------------------------------------------------------------------
# Fastener-level judgement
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


def _dilate_local(m8, size):
    """Elliptic dilation of a small blob, done only around its bounding box
    (same result as dilating the whole image, much faster)."""
    out = np.zeros(m8.shape, bool)
    ys, xs = np.nonzero(m8)
    if len(xs) == 0:
        return out
    r = size // 2 + 1
    y0, y1 = max(ys.min() - r, 0), min(ys.max() + r + 1, m8.shape[0])
    x0, x1 = max(xs.min() - r, 0), min(xs.max() + r + 1, m8.shape[1])
    ker = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))
    out[y0:y1, x0:x1] = cv2.dilate(m8[y0:y1, x0:x1], ker) > 0
    return out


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
        ring = (_dilate_local(m8, 2 * k + 41) & ~_dilate_local(m8, 2 * k + 1)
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
