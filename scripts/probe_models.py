#!/usr/bin/env python3
"""Probe G4F catalog models with NO API key and keep the ones that answer.

Usage:
    python scripts/probe_models.py                      # probe all catalog models
    python scripts/probe_models.py --limit 20           # probe the first 20 (most requested)
    python scripts/probe_models.py --out working.json   # write results to a file

A model counts as working when chat/completions returns HTTP 200 with a
non-empty assistant message. Each request has its own timeout, and the
whole run is bounded by a small thread pool to avoid hammering the gateway.
"""

import argparse
import json
import logging
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from bridge.apiless_discovery import (  # noqa: E402
    CHAT_URL, ProbeResult, dump_catalog, fetch_catalog,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("probe")

PROMPT = "Reply with the single word OK."


def probe_one(raw_id: str, timeout: float) -> ProbeResult:
    body = json.dumps({
        "model": raw_id,
        "messages": [{"role": "user", "content": PROMPT}],
        "max_tokens": 16,
        "stream": False,
    }).encode("utf-8")
    req = urllib.request.Request(
        CHAT_URL,
        data=body,
        headers={"Content-Type": "application/json", "User-Agent": "g4f-bridge-apiless/0.1"},
        method="POST",
    )
    start = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = resp.status
            payload = json.loads(resp.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        return ProbeResult(raw_id, False, status=e.code, latency_s=time.monotonic() - start,
                           error=e.read(300).decode("utf-8", "replace"))
    except Exception as e:  # timeouts, DNS, reset connections
        return ProbeResult(raw_id, False, latency_s=time.monotonic() - start,
                           error=f"{type(e).__name__}: {e}")

    latency = time.monotonic() - start
    try:
        content = payload["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError, TypeError):
        content = ""
    if not content.strip():
        return ProbeResult(raw_id, False, status=status, latency_s=latency,
                           error="empty or malformed completion")
    return ProbeResult(raw_id, True, status=status, latency_s=latency, sample=content.strip()[:120])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="probe only the N most requested models")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--timeout", type=float, default=25.0)
    ap.add_argument("--out", default="working_models.json")
    args = ap.parse_args()

    models = fetch_catalog()
    models.sort(key=lambda m: m.requests, reverse=True)
    if args.limit:
        models = models[: args.limit]
    log.info("Probing %d models with %d workers, %.0fs timeout", len(models), args.workers, args.timeout)

    results: list[ProbeResult] = []
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(probe_one, m.raw_id, args.timeout): m for m in models}
        for fut in as_completed(futures):
            r = fut.result()
            results.append(r)
            mark = "OK  " if r.ok else "FAIL"
            log.info("%s %-60s %s", mark, r.raw_id, r.error or f"{r.latency_s:.1f}s")

    working = [r for r in results if r.ok]
    out = {
        "catalog_size": len(models),
        "working_count": len(working),
        "working": [r.raw_id for r in sorted(working, key=lambda r: r.latency_s or 0)],
        "results": [r.__dict__ for r in results],
        "catalog": dump_catalog(models),
    }
    Path(args.out).write_text(json.dumps(out, indent=2))
    log.info("%d/%d working. Wrote %s", len(working), len(models), args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
