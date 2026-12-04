"""Usage: python run.py REAL.png CAD.png MASK.bmp PARTS.json [out_prefix]"""
import json, os, sys
from partcheck.detect import load_pair, align, analyse_fasteners
from partcheck.viz import render


def main(real_p, cad_p, mask_p, json_p, out="out/result"):
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    real, cad, mask, parts = load_pair(real_p, cad_p, mask_p, json_p)
    cad_w, mask_w, H = align(real, cad, mask)
    results = analyse_fasteners(real, mask_w, parts)
    render(real, cad_w, mask_w, results, out)
    json.dump(results, open(out + ".json", "w"), indent=2)
    for s in ("PRESENT", "ABSENT", "UNCERTAIN", "NOT_JUDGED", "NOT_VISIBLE"):
        names = [r["name"] for r in results if r["status"] == s]
        print(f"{s} ({len(names)}): {', '.join(names)}")
    return results


if __name__ == "__main__":
    a = sys.argv[1:]
    main(*a[:4], *(a[4:5]))
