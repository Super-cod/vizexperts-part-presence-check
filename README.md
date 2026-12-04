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
Python 3.8+, about 1 GB RAM for the 4032x3024 set, 4 to 20 s per run on a laptop CPU.
Pass the real photo, CAD, mask and JSON of the *same* set, in that order.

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

## Results on both sets (checked against the photos by eye)

| set / photo | what is really in the photo | tool output |
| --- | --- | --- |
| TestCase2 BG_00 | two top bolts missing | both found absent, rest present |
| top BG_00 | all 5 front bolts present | bolts/nuts/washers present; `slanted_plate` and `small_washer_1` wrongly ABSENT |
| top TestImage | top-right bolt missing | top-right washer/nut found absent, but several false ABSENT on other bolts (camera pose differs from the CAD view) |
| top TestImage2, 3 | all 5 front bolts present | mostly PRESENT/UNCERTAIN, a few false ABSENT on washers and `slanted_plate` |

Panels and JSON for every run are in `out/set1_top/` and `out/set2_TestCase2/`.

## Limits

- Set 2 (4032x3024) has a lower hit rate than set 1: small washers/nuts hidden under a bolt head and internal plates (`slanted_plate`) are scored on outlines that are not visible in the photo, so they can be wrongly ABSENT. Read PRESENT/ABSENT on the visible bolts as the result and treat the rest as UNCERTAIN.
- Works when the photo is close to the CAD view (planar homography). For other poses see `ARCHITECTURE.md`.
- Small, mostly hidden parts are unreliable, hence `UNCERTAIN` / `NOT_VISIBLE`.
- Thresholds were set by eye on one sample. More labelled pairs are needed to calibrate them.

## Problem 2

See [ARCHITECTURE.md](ARCHITECTURE.md).
