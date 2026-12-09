"""Ejecutor neuronal real (X3/X4) para `SkillEngine` (`--llm-exec-cmd`).

Lee por stdin el JSON `{model_id, unit_id, prompt_template, context}` enviado por
`ExternalCommandLlmRunner`, invoca la API de Anthropic con `ANTHROPIC_API_KEY` y devuelve
`{"payload", "input_tokens", "output_tokens", "cost_usd"}` por stdout.
"""

import json
import os
import sys
import urllib.request

DEFAULT_MODEL = os.environ.get("SKILLC_EXEC_MODEL", "claude-haiku-4-5-20251001")
INPUT_USD_PER_M = 1.00
OUTPUT_USD_PER_M = 5.00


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


def main() -> None:
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        print("ANTHROPIC_API_KEY no definida", file=sys.stderr)
        sys.exit(2)

    req = json.load(sys.stdin)
    requested = (req.get("model_id") or "").strip()
    valid_models = {"claude-haiku-4-5-20251001", "claude-sonnet-4-5-20250929"}
    model = requested if requested in valid_models else DEFAULT_MODEL

    tmpl = req.get("prompt_template") or (
        "Follow the upstream context carefully and return ONLY a valid JSON object."
    )
    ctx = req.get("context", {})
    upstream = ctx.get("included_upstream", {})
    # Enviar SOLO entradas compactas si hay upstream (no reenviar campos gigantes brutos si X1 ya filtró!)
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

    body = json.dumps(
        {
            "model": model,
            "max_tokens": 1024,
            "temperature": 0.0,
            "messages": [{"role": "user", "content": user_msg}],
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
    with urllib.request.urlopen(http_req, timeout=90) as resp:
        obj = json.loads(resp.read().decode("utf-8"))

    text = "".join(b.get("text", "") for b in obj.get("content", []) if b.get("type") == "text")
    cleaned = strip_fences(text)
    usage = obj.get("usage", {})
    in_tok = int(usage.get("input_tokens", 0))
    out_tok = int(usage.get("output_tokens", 0))
    cost = round((in_tok * INPUT_USD_PER_M + out_tok * OUTPUT_USD_PER_M) / 1_000_000.0, 6)

    print(
        json.dumps(
            {
                "payload": cleaned,
                "input_tokens": in_tok,
                "output_tokens": out_tok,
                "cost_usd": cost,
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
