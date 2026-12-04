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

Example (data from the shared folder, `TestCase2`):

```bash
python run.py BG_00.png FG_00.png Mask_00_00.bmp 0000.json out/BG_00
```

`BG_00.png` is the real photo, `FG_00.png` the CAD render, `Mask_00_00.bmp` the stencil mask.
Outputs:

| file | what |
| --- | --- |
| `out/*_panel.jpg` | 2x2 summary: present on real + CAD, absent on real + CAD |
| `out/*_present_real.jpg` | present parts highlighted green on the real photo |
| `out/*_absent_real.jpg` | absent parts outlined red where they should be |
| `out/*.json` | per-part status and score |

## Method

1. **Align** the CAD view and its mask to the real photo with a homography (ECC on gradient images, coarse to fine). The warped mask now says where each part should be in the real photo.
2. **Score** each part by *outline edge support*: the share of the part's mask outline that lies within a small distance (0.35% of image width) of an edge in the real photo. A mounted part draws its outline into the photo; a missing one leaves a hole or bare surface, so the outline has no support.
3. **Decide:** score >= 0.70 `PRESENT`, < 0.50 `ABSENT`, between `UNCERTAIN`. Parts with fewer than 150 mask pixels (hidden from this camera angle) are `NOT_VISIBLE` and not judged.

## Result on the sample

`Bolts_M8_1` and `Bolts_M8_2` (the two top bolts on the plate) are absent in the real photo, only the holes are there. The two bottom bolts, the plate, the box and the side bolts are present. `Small_Washer_1` is uncertain (tiny, partly hidden). 19 parts have no pixels in this view and are listed `NOT_VISIBLE`.

See `out/BG_00.json`, `out/BG_00_panel.jpg`.

## Limits

- Works when the photo is close to the CAD view (planar homography). For other poses see `ARCHITECTURE.md`.
- Small, mostly hidden parts are unreliable, hence `UNCERTAIN` / `NOT_VISIBLE`.
- Thresholds were set by eye on one sample. More labelled pairs are needed to calibrate them.

## Problem 2

See [ARCHITECTURE.md](ARCHITECTURE.md).
