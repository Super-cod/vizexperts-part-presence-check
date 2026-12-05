"""Usage: python run.py REAL.png CAD.png MASK.bmp PARTS.json [out_prefix]

Checks which parts of the CAD (named in PARTS.json, located by their stencil
value in MASK.bmp) are present or absent in the real photo, prints the result
and writes <out_prefix>_panel.jpg, _present_real.jpg, _absent_real.jpg, .json.
"""
import json
import os
import sys

from partcheck.detect import load_pair, align, analyse_fasteners
from partcheck.viz import render

STATUSES = ("PRESENT", "ABSENT", "UNCERTAIN", "NOT_JUDGED", "NOT_VISIBLE")


def main(real_p, cad_p, mask_p, json_p, out="out/result"):
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    real, cad, mask, parts = load_pair(real_p, cad_p, mask_p, json_p)
    cad_w, mask_w, _ = align(real, cad, mask)
    results = analyse_fasteners(real, mask_w, parts)
    render(real, cad_w, mask_w, results, out)
    with open(out + ".json", "w") as f:
        json.dump(results, f, indent=2)
    for s in STATUSES:
        names = [r["name"] for r in results if r["status"] == s]
        print(f"{s} ({len(names)}): {', '.join(names)}")
    return results


if __name__ == "__main__":
    args = sys.argv[1:]
    if len(args) not in (4, 5):
        sys.exit(__doc__)
    main(*args)
