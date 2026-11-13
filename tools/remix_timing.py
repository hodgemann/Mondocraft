#!/usr/bin/env python3
"""Time remix warm-up and clicks on a prompts.json-format fixture. Prints counts and timings only, never prompt text.

Every data path of the server is pointed at a throwaway folder (as dev/remix_try.py does), so the run reads no saved
prompts, rejections, history or config of the user's and makes no network or paid model call.

    .venv/bin/python tools/remix_timing.py FIXTURE.json                 # image remixes
    .venv/bin/python tools/remix_timing.py FIXTURE.json --kind video
    .venv/bin/python tools/remix_timing.py FIXTURE.json --model en_core_web_sm

Steps: warm-up (server.warm_remix), whether the image docs survived the other kinds' parse, the first click of Fever
dream, Splice and Metamorphosis, a click after a last_used bump, a click after saving one new prompt, and a click
with a new 12+ word prompt-box anchor. Ends with the process's resident memory with every doc held.
"""
import argparse
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
NEW_PROMPT = ("A patient tortoise carries a tiny glass lighthouse across a frozen meadow at dawn, "
              "soft film grain, wide angle, muted colours")
ANCHOR = ("A brass diving bell rests on a sunlit desert dune while seven paper kites circle "
          "above it, painted in gouache")


def rss_mb() -> float:
    for line in Path("/proc/self/status").read_text().splitlines():
        if line.startswith("VmRSS:"):
            return int(line.split()[1]) / 1024
    return 0.0


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("fixture", type=Path, help="a prompts.json-format file (never the real prompts.json)")
    ap.add_argument("--kind", default="image", choices=("image", "video"))
    ap.add_argument("--model", help="spaCy model (sets MONDOCRAFT_SPACY_MODEL)")
    args = ap.parse_args()
    if args.fixture.resolve() == (ROOT / "prompts.json").resolve():
        sys.exit("This tool is for fixtures only; it does not read the real prompts.json.")
    if args.model:
        os.environ["MONDOCRAFT_SPACY_MODEL"] = args.model
    sys.path.insert(0, str(ROOT))
    import server
    import prompt_nlp

    tmp = Path(tempfile.mkdtemp(prefix="mondocraft-timing-"))
    try:
        items = json.loads(args.fixture.read_text())
        (tmp / "prompts.json").write_text(json.dumps(items))
        patches = [patch.object(server, name, value) for name, value in (
            ("PROMPTS", tmp / "prompts.json"), ("REMIX_REJECTIONS", tmp / "remix_rejections.json"),
            ("CONFIG", tmp / "config.json"), ("PROMPT_KEY", tmp / "prompts.key"), ("HISTORY", tmp / "history.jsonl"),
            ("PROMPT_SUCCESSES", {}), ("IMAGE_PROMPT_USES", {}), ("_recent_remixes", {}))
            if hasattr(server, name)]
        for p in patches:
            p.start()
        kinds = {k: len(server._remix_sources(k)[0]) for k in ("image", "video", "3d")}
        print(f"model {prompt_nlp.model_name()}; {len(items)} prompts; sources {kinds}")

        def timed(label, fn):
            start = time.perf_counter()
            try:
                fn()
                note = ""
            except ValueError as e:
                note = f" (no draft: {type(e).__name__})"
            print(f"{label:<34}{time.perf_counter() - start:7.2f} s{note}", flush=True)

        timed("warm-up", server.warm_remix)
        image = server._remix_sources("image")[0]
        print(f"image docs cached after warm-up    {sum(t in prompt_nlp._docs for t in image)} of {len(image)}")
        offered = server.remix_styles()
        for style in ("fever", "splice", "metamorph"):
            if style in offered:
                timed(f"first click: {style}", lambda: server.remix_draft(args.kind, None, style))
        timed("second click: fever", lambda: server.remix_draft(args.kind, None, "fever"))
        timed("second click: splice", lambda: server.remix_draft(args.kind, None, "splice"))
        bumped = next(p for p in json.loads((tmp / "prompts.json").read_text()) if p["kind"] == args.kind)
        server.save_prompt(bumped["text"], bumped["model"], kind=args.kind)   # a last_used bump, as a generation does
        timed("fever after a last_used bump", lambda: server.remix_draft(args.kind, None, "fever"))
        server.save_prompt(NEW_PROMPT, "test", t2i=True, kind=args.kind)
        timed("fever after adding one prompt", lambda: server.remix_draft(args.kind, None, "fever"))
        timed("splice after adding one prompt", lambda: server.remix_draft(args.kind, None, "splice"))
        timed("fever with a new anchor", lambda: server.remix_draft(args.kind, None, "fever", ANCHOR))
        print(f"docs held {len(prompt_nlp._docs)}; resident memory {rss_mb():.0f} MB")
        for p in patches:
            p.stop()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        try:
            import prompt_remix
            prompt_remix._reset_pool()
        except Exception:
            pass


if __name__ == "__main__":
    main()
