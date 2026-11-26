"""Copy the 24 case PDFs into cases/ and render every page to docs/CASE-0NN/pNN.jpg for the page viewer.

Usage (from SolarBear_메탄데모/): python tools/render_pages.py <folder with SolarBear_최종제출_setNN.pdf>
Needs PyMuPDF.
"""
import json
import re
import shutil
import sys
from pathlib import Path

import fitz

ROOT = Path(__file__).resolve().parent.parent


def main():
    src = Path(sys.argv[1])
    (ROOT / "cases").mkdir(exist_ok=True)
    index = {}
    for pdf in sorted(src.glob("SolarBear_*_set??.pdf")):
        cid = "CASE-0" + re.search(r"set(\d\d)", pdf.name).group(1)
        shutil.copy2(pdf, ROOT / "cases" / pdf.name)
        out = ROOT / "docs" / cid
        out.mkdir(parents=True, exist_ok=True)
        doc = fitz.open(pdf)
        for i, page in enumerate(doc, start=1):
            pix = page.get_pixmap(matrix=fitz.Matrix(1.5, 1.5))
            pix.save(out / f"p{i:02d}.jpg", jpg_quality=72)
        index[cid] = {"file": pdf.name, "pages": len(doc)}
        print(cid, len(doc), "pages")
    (ROOT / "docs" / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
