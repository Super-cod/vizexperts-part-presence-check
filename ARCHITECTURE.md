# Problem 2: checking part location and dimensions against CAD

Problem 1 answers "is the part there". This extends it to "is it in the right place and the right size".

## Pipeline

```
real photo ──► 1. camera/pose alignment ──► 2. per-part localisation ──► 3. metric comparison ──► 4. report
CAD render + stencil mask + part map ─────────┘            ▲
                                              CAD geometry (3D model, part CAD dims)
```

1. **Alignment.** Estimate the camera pose of the real photo against the CAD.
   - Photos are not taken from the exact CAD camera, so a 2D homography (done in Problem 1) only works for near-planar views.
   - For a general case: render the CAD from candidate poses and refine with a render-and-compare loop, or solve PnP from 2D-3D correspondences. Correspondences come from learned keypoints (SuperPoint + LightGlue) or from fiducial markers (ArUco/AprilTags) stuck on the fixture. Markers also fix real-world scale.
2. **Per-part localisation in the real photo.**
   - Use the aligned stencil mask as a prior (a region of interest per part).
   - Inside each ROI, run a part-specific detector/segmenter. A small model fine-tuned on synthetic data works well here: the CAD renders come for free, with randomised lighting, backgrounds and textures (domain randomisation), and the stencil mask is the label. SAM-style promptable segmentation with the ROI as a prompt is a good bootstrap.
   - Output: a mask or oriented box and a confidence per part. A low-confidence ROI is an "absent" candidate (Problem 1).
3. **Metric comparison.**
   - **Location:** compare the detected part centroid/pose with the CAD one after alignment. Report offset in mm (scale from the markers or from a known part, e.g. plate width), plus rotation. Flag if offset > tolerance (e.g. 2 mm).
   - **Dimensions:** measure the detected part width/height/diameter in pixels, convert to mm, compare to CAD nominal with tolerance. For small fasteners, fit a hexagon/circle to the contour for sub-pixel accuracy.
   - **Depth/height** (bolt protrusion, tilt): add a second camera or a depth sensor (stereo, ToF/structured light), or use multi-view reconstruction, then compare the point cloud to the CAD mesh (ICP, per-part point-to-mesh distance).
4. **Report.** Per part: `present`, `position error (mm)`, `size error (mm)`, `pass/fail`, `confidence`. Overlay in colour on the photo (green pass, amber out of tolerance, red absent). Low-confidence results go to a human review queue instead of auto pass/fail.

## Practical considerations

- **Fixed rig beats handheld.** A fixed camera, lighting and a marker board cut alignment error and make mm measurements trustworthy.
- **Occlusion.** Some parts are hidden from a given view (see `NOT_VISIBLE` in Problem 1). Use several views and merge results; a part is only judged in a view where its CAD pixel count is large enough.
- **Tolerance model.** Take tolerances from the drawing per part type. Calibrate thresholds on a labelled set of good and bad assemblies.
- **Evaluation.** Track precision/recall for presence, and mean absolute position/size error against hand-measured ground truth. Be strict on false "pass" for safety-critical fasteners.
- **Deployment.** Batch service (queue + GPU worker) or edge device on the line. Store photo, pose, per-part result and the model version for audit.
