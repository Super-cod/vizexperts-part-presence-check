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
2. **Group parts into fasteners.** A bolt is several CAD parts stacked at one spot (bolt/hex-nut head, washer, small nuts), and most of them are hidden under the head. Every bolt or hex-nut part with a visible head (>= 1500 px) is one fastener; the washers and nuts sitting under its head belong to it.
3. **Judge each fastener once**, using two signals on its head region:
   - *edge support*: share of the head outline that lies within 0.35% of the image width of an edge in the real photo;
   - *contrast*: colour difference (Lab) between the head region and the plate around it, best over small shifts (+-2% of width) to absorb alignment drift.
   `PRESENT` if edge >= 0.5 or contrast >= 20; `ABSENT` if edge < 0.25, or edge < 0.5 with contrast < 10; otherwise `UNCERTAIN`. The parts in the group inherit the verdict.
4. Big structural parts (box, plate, cover) and small parts that belong to no visible fastener are `NOT_JUDGED`; parts with < 150 mask pixels in this view are `NOT_VISIBLE`.

## Results on both sets (checked against the photos by eye)

| set / photo | what is really in the photo | tool output |
| --- | --- | --- |
| TestCase2 BG_00 | two top bolts missing | `Bolts_M8_1`, `Bolts_M8_2` ABSENT, 5 other bolts PRESENT |
| top BG_00 | all 5 front bolts | all PRESENT |
| top TestImage | top-right bolt missing | top-right washer, nut and bolt (`large_washer_1`, `M8_nuts_6`, hex nut 1.021) ABSENT, rest PRESENT |
| top TestImage2 | all 5 front bolts | all PRESENT |
| top TestImage3 | all 5 front bolts | all PRESENT |

All 5 runs agree with what is visible in the photos. Panels and JSON for every run are in `out/top_set/` and `out/TestCase2/`.

## Limits

- The thresholds were chosen on these two sets (5 photos, 1 real missing-bolt case in set 2, 2 in set 1). They agree with the photos here, but this is a small sample: expect to re-tune on new parts or lighting.
- Only fasteners with a visible head are judged. Small washers/nuts hidden under a head, internal parts and the structural parts are `NOT_JUDGED` or `NOT_VISIBLE`, not guessed.
- Works when the photo is close to the CAD view (planar homography). The overlays on photos taken from a slightly different angle (set 2 TestImage) sit a little off the real bolts; the verdict still holds because of the shift tolerance. For other poses see `ARCHITECTURE.md`.
- Part names containing "bolt" or "hex" are treated as fastener heads.

## Problem 2

See [ARCHITECTURE.md](ARCHITECTURE.md).
