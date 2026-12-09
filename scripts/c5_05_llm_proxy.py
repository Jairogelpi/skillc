"""Proxy LLM unificado con control presupuestario PRE-FLIGHT endurecido y bloqueo atómico (C5.05).

Garantías implementadas:
  - Cota superior matemática de tokens de entrada: `len(utf8_bytes) + 256` (en BPE cada token
    consume al menos 1 byte; nunca subestima el coste máximo de entrada).
  - Bloqueo atómico (`O_CREAT | O_EXCL`) sobre `<ledger>.lock` durante toda la reserva + llamada
    HTTP + registro, evitando carreras concurrentes y sobrepasos de presupuesto.
  - Registro obligatorio en JSONL de TODAS las llamadas: `ok`, `blocked_preflight` y `error`.

Modos (`--mode`):
  - `exec`: protocolo de `SkillEngine` (`ExternalCommandLlmRunner`).
  - `raw`: llamada directa `{prompt, max_tokens, model}`.
  - `self-test-preflight`: verificación sin red (`$0.00`) del corte pre-flight y de la cota 1B/tok.
"""

import argparse
import contextlib
import datetime
import json
import os
import sys
import tempfile
import time
import urllib.request

DEFAULT_MODEL = "claude-haiku-4-5-20251001"
VALID_MODELS = {
    "claude-haiku-4-5-20251001": (1.00, 5.00),
    "claude-sonnet-4-5-20250929": (3.00, 15.00),
}


class BudgetBlockedError(Exception):
    pass


def strip_fences(text: str) -> str:
    s = text.strip()
    if s.startswith("```"):
        lines = s.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        return "\n".join(lines).strip()
    return s


@contextlib.contextmanager
def ledger_lock(ledger_path: str, timeout_s: float = 60.0):
    """Bloqueo atómico de archivo para serializar reservas y llamadas al proveedor."""
    if not ledger_path:
        yield
        return
    os.makedirs(os.path.dirname(os.path.abspath(ledger_path)), exist_ok=True)
    lock_path = f"{ledger_path}.lock"
    deadline = time.monotonic() + timeout_s
    fd = None
    while True:
        try:
            fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, f"{os.getpid()}\n".encode("ascii"))
            os.close(fd)
            break
        except FileExistsError:
            if time.monotonic() > deadline:
                raise TimeoutError(f"Timeout esperando lock de ledger: {lock_path}")
            time.sleep(0.05)
    try:
        yield
    finally:
        try:
            os.unlink(lock_path)
        except OSError:
            pass


def read_spent_usd(ledger_path: str) -> float:
    if not ledger_path or not os.path.exists(ledger_path):
        return 0.0
    total = 0.0
    with open(ledger_path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
                if rec.get("status") == "ok":
                    total += float(rec.get("cost_usd", 0.0))
            except json.JSONDecodeError:
                continue
    return total


def append_ledger(ledger_path: str, record: dict) -> None:
    if not ledger_path:
        return
    os.makedirs(os.path.dirname(os.path.abspath(ledger_path)), exist_ok=True)
    with open(ledger_path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        fh.flush()


def guaranteed_max_call_usd(prompt: str, max_tokens: int, model: str) -> float:
    """Cota superior garantizada: 1 byte UTF-8 <= 1 token BPE (+256 overhead de protocolo)."""
    in_rate, out_rate = VALID_MODELS.get(model, (1.00, 5.00))
    upper_in_tokens = len(prompt.encode("utf-8")) + 256
    return (upper_in_tokens * in_rate + max_tokens * out_rate) / 1_000_000.0


def invoke_anthropic_preflight(
    prompt: str,
    model: str,
    max_tokens: int,
    ledger_path: str,
    hard_cap_usd: float,
    arm: str,
    phase: str,
    mode: str,
) -> dict:
    model = model if model in VALID_MODELS else DEFAULT_MODEL
    in_rate, out_rate = VALID_MODELS[model]
    upper_max_usd = guaranteed_max_call_usd(prompt, max_tokens, model)

    with ledger_lock(ledger_path):
        spent_before = read_spent_usd(ledger_path)
        now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()

        if spent_before + upper_max_usd > hard_cap_usd + 1e-12:
            rec = {
                "timestamp": now_iso,
                "arm": arm,
                "phase": phase,
                "mode": mode,
                "model": model,
                "max_tokens": max_tokens,
                "spent_before_usd": round(spent_before, 6),
                "guaranteed_max_call_usd": round(upper_max_usd, 6),
                "hard_cap_usd": round(hard_cap_usd, 6),
                "input_tokens": 0,
                "output_tokens": 0,
                "cost_usd": 0.0,
                "spent_after_usd": round(spent_before, 6),
                "status": "blocked_preflight",
            }
            append_ledger(ledger_path, rec)
            raise BudgetBlockedError(
                f"PRE-FLIGHT BUDGET BLOCK: spent=${spent_before:.6f} + "
                f"guaranteed_max_call=${upper_max_usd:.6f} > cap=${hard_cap_usd:.6f}"
            )

        api_key = os.environ.get("ANTHROPIC_API_KEY")
        if not api_key:
            raise RuntimeError("ANTHROPIC_API_KEY no definida")

        body = json.dumps(
            {
                "model": model,
                "max_tokens": max_tokens,
                "temperature": 0.0,
                "messages": [{"role": "user", "content": prompt}],
            }
        ).encode("utf-8")

        http_req = urllib.request.Request(
            "https://api.anthropic.com/v1/messages",
            data=body,
            headers={
                "x-api-key": api_key,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(http_req, timeout=90) as resp:
                obj = json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            err_rec = {
                "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                "arm": arm,
                "phase": phase,
                "mode": mode,
                "model": model,
                "max_tokens": max_tokens,
                "spent_before_usd": round(spent_before, 6),
                "guaranteed_max_call_usd": round(upper_max_usd, 6),
                "hard_cap_usd": round(hard_cap_usd, 6),
                "input_tokens": 0,
                "output_tokens": 0,
                "cost_usd": 0.0,
                "spent_after_usd": round(spent_before, 6),
                "status": "error",
                "error": str(exc)[:300],
            }
            append_ledger(ledger_path, err_rec)
            raise

        text = "".join(
            b.get("text", "") for b in obj.get("content", []) if b.get("type") == "text"
        )
        usage = obj.get("usage", {})
        in_tok = int(usage.get("input_tokens", 0))
        out_tok = int(usage.get("output_tokens", 0))
        cost = round((in_tok * in_rate + out_tok * out_rate) / 1_000_000.0, 6)
        spent_after = round(spent_before + cost, 6)

        rec = {
            "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "arm": arm,
            "phase": phase,
            "mode": mode,
            "model": model,
            "max_tokens": max_tokens,
            "spent_before_usd": round(spent_before, 6),
            "guaranteed_max_call_usd": round(upper_max_usd, 6),
            "hard_cap_usd": round(hard_cap_usd, 6),
            "input_tokens": in_tok,
            "output_tokens": out_tok,
            "cost_usd": cost,
            "spent_after_usd": spent_after,
            "status": "ok",
        }
        append_ledger(ledger_path, rec)

        return {
            "text": text,
            "input_tokens": in_tok,
            "output_tokens": out_tok,
            "cost_usd": cost,
            "spent_after_usd": spent_after,
        }


def run_self_test_preflight() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        ledger = os.path.join(tmp, "test_ledger.jsonl")
        append_ledger(
            ledger,
            {
                "timestamp": "2026-12-09T00:00:00+00:00",
                "arm": "self_test",
                "phase": "seed",
                "mode": "raw",
                "model": DEFAULT_MODEL,
                "cost_usd": 0.175,
                "status": "ok",
            },
        )
        blocked = False
        reason = ""
        try:
            # 1000 bytes -> >= 1256 in tokens + 1000 out tokens -> $0.006256 -> $0.181256 > $0.180
            invoke_anthropic_preflight(
                prompt="x" * 1000,
                model=DEFAULT_MODEL,
                max_tokens=1000,
                ledger_path=ledger,
                hard_cap_usd=0.180,
                arm="self_test",
                phase="preflight_check",
                mode="raw",
            )
        except BudgetBlockedError as exc:
            blocked = True
            reason = str(exc)

        with open(ledger, "r", encoding="utf-8") as fh:
            entries = [json.loads(line) for line in fh if line.strip()]
        assert blocked, "El proxy NO bloqueó la llamada por encima del tope!"
        assert entries[-1]["status"] == "blocked_preflight"
        assert not os.path.exists(f"{ledger}.lock"), "Lock huérfano!"
        print(
            json.dumps(
                {
                    "self_test_preflight": "PASS",
                    "upper_bound_formula": "1_byte_per_token_plus_256",
                    "blocked_reason": reason,
                    "ledger_entries": len(entries),
                }
            )
        )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--mode",
        choices=["exec", "raw", "self-test-preflight"],
        default="exec",
    )
    args = parser.parse_args()

    if args.mode == "self-test-preflight":
        run_self_test_preflight()
        return

    ledger_path = os.environ.get("C5_05_LEDGER_PATH", "")
    hard_cap_usd = float(os.environ.get("C5_05_HARD_CAP_USD", "0.18"))
    arm = os.environ.get("C5_05_ARM", "unknown")
    phase = os.environ.get("C5_05_PHASE", args.mode)
    default_max_tokens = int(os.environ.get("C5_05_MAX_TOKENS", "300"))

    req = json.load(sys.stdin)
    try:
        if args.mode == "exec":
            model = (req.get("model_id") or DEFAULT_MODEL).strip()
            tmpl = req.get("prompt_template") or (
                "Follow the upstream context carefully and return ONLY a valid JSON object."
            )
            ctx = req.get("context", {})
            upstream = ctx.get("included_upstream", {})
            compact_inputs = {
                k: v
                for k, v in (ctx.get("included_inputs") or {}).items()
                if not (isinstance(v, str) and len(v) > 4000 and upstream)
            }
            user_msg = (
                f"{tmpl}\n\n"
                f"Inputs (metadata/question):\n{json.dumps(compact_inputs, ensure_ascii=False)}\n\n"
                f"Upstream compiled context:\n{json.dumps(upstream, ensure_ascii=False)}\n\n"
                "Return ONLY valid raw JSON (no markdown fences, no commentary)."
            )
            res = invoke_anthropic_preflight(
                prompt=user_msg,
                model=model,
                max_tokens=default_max_tokens,
                ledger_path=ledger_path,
                hard_cap_usd=hard_cap_usd,
                arm=arm,
                phase=phase,
                mode="exec",
            )
            print(
                json.dumps(
                    {
                        "payload": strip_fences(res["text"]),
                        "input_tokens": res["input_tokens"],
                        "output_tokens": res["output_tokens"],
                        "cost_usd": res["cost_usd"],
                    },
                    ensure_ascii=False,
                )
            )
        else:
            model = (req.get("model") or DEFAULT_MODEL).strip()
            max_tokens = int(req.get("max_tokens", default_max_tokens))
            prompt = req["prompt"]
            res = invoke_anthropic_preflight(
                prompt=prompt,
                model=model,
                max_tokens=max_tokens,
                ledger_path=ledger_path,
                hard_cap_usd=hard_cap_usd,
                arm=arm,
                phase=phase,
                mode="raw",
            )
            print(json.dumps(res, ensure_ascii=False))
    except BudgetBlockedError as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(42)
    except Exception as exc:
        print(f"proxy error: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
