#!/usr/bin/env python3
"""Run the offline KSI evaluation. Prints aggregate metrics as JSON.

python3 scripts/ksi_eval.py                # metrics on tests/fixtures/ksi_eval.json
python3 scripts/ksi_eval.py --scale 340    # also time the lexical legs on ~12k docs
python3 scripts/ksi_eval.py --per-query    # include per-query rows (synthetic queries only)
"""
import argparse
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "cloudflare"))
import ksi_eval  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fixture", default=str(ROOT / "tests" / "fixtures" / "ksi_eval.json"))
    ap.add_argument("--scale", type=int, default=0)
    ap.add_argument("--per-query", action="store_true")
    args = ap.parse_args()
    corpus = json.loads(pathlib.Path(args.fixture).read_text())
    out = ksi_eval.evaluate(corpus, repeat=5)
    if not args.per_query:
        out.pop("per_query")
    if args.scale:
        big = ksi_eval.scaled_corpus(corpus, args.scale)
        timed = ksi_eval.evaluate(big, repeat=3)
        out["scaled_docs"] = len(big["docs"])
        out["scaled_p50_ms"] = timed["p50_ms"]
        out["scaled_p95_ms"] = timed["p95_ms"]
    print(json.dumps(out))
    return 0 if out["privacy_leaks"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
