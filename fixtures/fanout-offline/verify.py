"""Check of the combined candidate: renderer must use the parser's error name."""
import json, os, pathlib, sys
sc = json.loads(pathlib.Path("scenario.json").read_text())
if sc.get("fail_flag") and pathlib.Path(sc["fail_flag"]).exists():
    print("verification flag present"); sys.exit(1)
p, r = pathlib.Path("area-1/parser.txt"), pathlib.Path("area-2/render.txt")
if p.exists() and r.exists() and "E_MISSING" not in r.read_text():
    print("renderer does not use the parser's error name"); sys.exit(1)
