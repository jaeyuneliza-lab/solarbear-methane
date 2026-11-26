"""Turn the setting #9 run outputs pulled from Studio into bridge/mock_cases.json.

Input: a JSON file {CASE-0NN: {id, file, job, ex, pages, docs, raw: {evidence, final, card}, validate}}
(or the same gzipped and base64-encoded). The three Instruct outputs are parsed here
with the bridge's own parser; the evidence check node (증빙 대조) sometimes stops before its closing brace.

Usage (from SolarBear_메탄데모/): python tools/build_mock.py <dump.json|dump.b64>
"""
import base64
import gzip
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "bridge"))
from bridge import loose_json  # noqa: E402


def parse(text):
    for tail in ("", "}", "]}", "\"]}"):
        objs = [o for o in loose_json(text + tail) if isinstance(o, dict)]
        if objs:
            return max(objs, key=len)
    return None


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    src = Path(sys.argv[1])
    raw = src.read_bytes()
    if src.suffix == ".b64":
        raw = gzip.decompress(base64.b64decode(raw))
    dump = json.loads(raw)
    out = {}
    for cid in sorted(dump):
        c = dict(dump[cid])
        r = c.pop("raw")
        for key in ("evidence", "final", "card"):
            c[key] = parse(r[key])
        out[cid] = c
        print(cid, c["final"] and c["final"].get("final_class"), "evidence" if c["evidence"] else "NO EVIDENCE")
    dest = ROOT / "bridge" / "mock_cases.json"
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("wrote", dest.name, len(out), "cases")


if __name__ == "__main__":
    main()
