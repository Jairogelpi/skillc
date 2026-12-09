"""Reintento único de B2-equal con max_tokens=16384 dentro del saldo restante de B2 ($0,2688)."""

from __future__ import annotations

import json
import re
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run_b2_dev import B2_DIR, DATA, EVAL_DIR, KEY_PATH, MODEL, PRICE_IN, PRICE_OUT, RESULTS_DIR, SCHEMA_SPEC, eval_script


def main() -> None:
    api_key = KEY_PATH.read_text(encoding="utf-8").strip()
    cases = json.loads((RESULTS_DIR / "dev_dataset.json").read_text(encoding="utf-8"))["cases"]
    refs = json.loads((EVAL_DIR / "dev_references.json").read_text(encoding="utf-8"))["references"]
    b2_prev = json.loads((RESULTS_DIR / "b2_dev.json").read_text(encoding="utf-8"))

    prompt_equal = (
        "Write a concise, complete Python 3 stdlib-only script (under 250 lines) with structural context projection, "
        "exact SHA-256 caching with dependency invalidation (including negative lookups and permission scope), "
        "and cost-aware cache bypass.\n"
        f"{SCHEMA_SPEC}\n"
        "Output ONLY valid Python inside ```python ... ```."
    )
    body = json.dumps({
        "model": MODEL,
        "max_tokens": 16384,
        "messages": [{"role": "user", "content": prompt_equal}],
    }).encode("utf-8")
    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages",
        data=body,
        headers={
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        },
        method="POST",
    )
    t0 = time.perf_counter()
    with urllib.request.urlopen(req, timeout=180) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    usage = data.get("usage", {})
    in_tok = int(usage.get("input_tokens", 0))
    out_tok = int(usage.get("output_tokens", 0))
    cost = in_tok * PRICE_IN + out_tok * PRICE_OUT
    text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
    m = re.search(r"```python\s*(.*?)```", text, re.DOTALL)
    code = m.group(1).strip() if m else text.strip()

    script_path = B2_DIR / "b2_equal.py"
    script_path.write_text(code + "\n", encoding="utf-8")
    ev = eval_script(script_path, cases, refs)

    prev_cost = b2_prev["comparators"]["b2_equal"]["build_cost_usd"]
    b2_prev["comparators"]["b2_equal"] = {
        "build_cost_usd": round(prev_cost + cost, 6),
        "attempts": 2,
        "build_input_tokens": in_tok,
        "build_output_tokens": out_tok,
        "build_latency_ms": elapsed_ms,
        "loc": len(code.splitlines()),
        "dev_eval": ev,
    }
    b2_prev["total_spent_usd"] = round(b2_prev["total_spent_usd"] + cost, 6)
    (RESULTS_DIR / "b2_dev.json").write_text(
        json.dumps(b2_prev, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"b2_equal (attempt 2): cost=${cost:.4f} total_b2=${b2_prev['total_spent_usd']:.4f} loc={len(code.splitlines())} eval={ev}")


if __name__ == "__main__":
    main()
