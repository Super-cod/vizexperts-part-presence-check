# Present / absent part detection (CAD vs real photo)

Take-home for the VizExperts AI Developer Intern role.

Given a real photo of a physical assembly, a CAD render of it, a stencil mask
(each part has a pixel value) and a JSON that maps part names to those pixel
values, this finds which parts of the CAD are **present** and which are
**absent** in the real photo, and highlights both.

## Run

```bash
pip install -r requirements.txt
python run.py REAL.png CAD.png MASK.bmp PARTS.json out/result
```

The shared Drive folder has two input sets. Both work with the same command
(file names are the ones in the folder, not the `_Real.jpeg` / `_CAD.png` names in the mail:
`BG_*` is the real photo, `FG_*` the CAD render):

```bash
# set 1: folder TestCase2 (2902x2176)
python run.py BG_00.png FG_00.png Mask_00_00.bmp 0000.json out/BG_00

# set 2: top level of the folder (4032x3024, 48 MB mask). One CAD view + mask,
# four real photos: BG_00.png, BG_00_TestImage.png, BG_00_TestImage2.png, BG_00_TestImage3.png
python run.py BG_00_TestImage.png FG_00.png Mask_00_00.bmp 0000.json out/TestImage
```

The two sets have different `0000.json` / mask files, so keep each set in its own directory.
Pass the real photo, CAD, mask and JSON of the *same* set, in that order.
Python 3.8+ with OpenCV and NumPy. On a laptop CPU a run takes about 10 s and 350 MB RAM
for the 2902x2176 set, about 20 s and 650 MB for the 4032x3024 set. Results are
deterministic: the same inputs and library versions give byte-identical outputs
(across OpenCV 4.11 / NumPy 1.26 and OpenCV 4.14 / NumPy 2.4 the verdicts are the same and
scores differ by < 0.005).

Outputs:

| file | what |
| --- | --- |
| `out/*_panel.jpg` | 2x2 summary: present parts on the real photo and the CAD (green), absent parts on the real photo (red outline at the expected position) and the CAD (red), plus a text summary |
| `out/*_present_real.jpg` | present parts highlighted green on the real photo |
| `out/*_absent_real.jpg` | absent parts outlined red where they should be on the real photo |
| `out/*.json` | per-part status, the fastener it was judged with, and both scores |

The console prints every part name grouped by status.

## Method

1. **Clean the mask.** The renderer anti-aliases part borders, so the 1-2 px ring between two parts gets an in-between value that is the id of some *other* part (e.g. `Bolts_M8_1` = 31 next to the plate = 2 gives 16 = `Bolts_M10_4`). Only the connected pieces of an id that contain a pixel with a uniform 3x3 neighbourhood are kept; the fringe becomes background. Without this, `Bolts_M10_4` (not visible in TestCase2 at all) was reported present.
2. **Align** the CAD render and its mask to the real photo, on blurred gradient images (they ignore the colour difference between render and photo):
   - exhaustive search over scale (0.85-1.15) and shift (+-8% of the width) at 1/10 resolution, scored by normalised cross-correlation;
   - ECC affine refinement at 1/10 and 1/5 resolution, kept only when it raises the correlation and the warp stays close to a similarity (no flip, no shear, scale 0.7-1.4).
   The warped mask now says where each part should be in the photo.
3. **Group parts into fasteners.** A bolt is several CAD parts stacked at one spot (bolt/hex-nut head, washer, small nuts), and most of them are hidden under the head. Every bolt or hex-nut part with a visible head (>= 1500 px) is one fastener; the washers and nuts whose centre lies under its head belong to it.
4. **Judge each fastener once**, from two signals on its head region:
   - *edge support*: share of the head outline that lies within 0.35% of the image width of a Canny edge in the photo;
   - *contrast*: colour difference (Lab) between the head region and the plate around it, best over small shifts (+-2% of the width).
   `ABSENT` if edge < 0.25. This is checked first: an empty hole also differs in colour from the plate, so contrast must not overrule a head outline that has no edges in the photo. Otherwise `PRESENT` if edge >= 0.5 or contrast >= 20; `ABSENT` if contrast < 10; else `UNCERTAIN` (drawn in amber). The parts of the group inherit the verdict.
5. Big structural parts (box, plate, cover) and small parts under no visible head are `NOT_JUDGED`; parts with < 150 mask pixels in this view are `NOT_VISIBLE`. Neither is guessed.

## Results (checked against the photos by eye)

| set / photo | what is really in the photo | tool output |
| --- | --- | --- |
| TestCase2 BG_00 | two top bolts on the plate missing | `Bolts_M8_1`, `Bolts_M8_2` ABSENT; the other 4 visible bolts PRESENT |
| top BG_00 | all bolts in place | all 7 visible fasteners PRESENT |
| top TestImage | top-right bolt missing | `hex nut ..._1.021` and its `large_washer_1` ABSENT; the other 6 PRESENT |
| top TestImage2 | all bolts in place | all 7 PRESENT |
| top TestImage3 | all bolts in place | all 7 PRESENT |

All 5 runs agree with the photos. Panels and JSON for every run are in `out/TestCase2/` and `out/top_set/`.

Scores of the judged fasteners over all 5 photos:

| | edge support | contrast |
| --- | --- | --- |
| present (31 fasteners) | 0.40 - 1.00 | 9.6 - 128 (the 9.6 one has edge 0.73) |
| absent (3 fasteners) | 0.00, 0.09, 0.42 | 6.9, 8.0, 23.2 |

Every present fastener with edge < 0.5 has contrast >= 24; every absent one has edge < 0.25 or contrast < 10.

## Limits

- The thresholds were set on these 5 photos, which have only 3 missing fasteners. They separate every case here, but the margins are modest (lowest present edge 0.40 vs. absent cut 0.25). Expect to re-tune on other parts, finishes or lighting.
- Only fasteners with a visible head are judged. Washers/nuts hidden under a head, internal parts and the structural parts are `NOT_JUDGED` or `NOT_VISIBLE`.
- The photo must be taken roughly from the CAD camera (affine alignment: same view up to scale, shift and a small tilt). For other poses see `ARCHITECTURE.md`.
- Part names containing "bolt" or "hex" are treated as fastener heads; another naming scheme needs that rule changed.

## Problem 2

See [ARCHITECTURE.md](ARCHITECTURE.md).
