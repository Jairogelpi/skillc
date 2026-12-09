"""Backend LLM externo genérico para `skillc compile --llm-cmd`.

Lee `SynthesisRequest` JSON por stdin, invoca el modelo configurado en la API de Anthropic
(solo si el usuario lo ejecuta explícitamente con `ANTHROPIC_API_KEY` definida) y devuelve
`SynthesisResponse` JSON por stdout con contabilidad exacta de tokens y coste USD.
"""

import json
import os
import sys
import urllib.request

MODEL = os.environ.get("SKILLC_COMPILE_MODEL", "claude-haiku-4-5-20251001")
# Tarifas registradas de Haiku 4.5 ($1.00 / 1M input, $5.00 / 1M output)
INPUT_USD_PER_M = 1.00
OUTPUT_USD_PER_M = 5.00


def strip_code_fences(text: str) -> str:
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

    req_data = json.load(sys.stdin)
    prompt = req_data["prompt"]

    schema_reminder = (
        "\n\nReturn ONLY raw JSON (no markdown fences) with this exact schema:\n"
        '{"backend_name": "anthropic:' + MODEL + '", '
        '"skill_archetype": "guide|procedure|toolkit|policy|hybrid", '
        '"units": [{"id": "u_...", "description": "...", "nature": "execute|decide|generate", '
        '"depends_on": [], "allowed_effects": ["READ_TASK"], "python_code": "... or null if requires_llm=true", '
        '"requires_llm": false, "llm_model_hint": null, "llm_prompt_template": "... or null", "source_evidence": "..."}], '
        '"notes": ["..."]}'
    )

    body = json.dumps(
        {
            "model": MODEL,
            "max_tokens": 4096,
            "temperature": 0.0,
            "messages": [{"role": "user", "content": prompt + schema_reminder}],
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
        resp_obj = json.loads(resp.read().decode("utf-8"))

    text = "".join(
        blk.get("text", "") for blk in resp_obj.get("content", []) if blk.get("type") == "text"
    )
    parsed = json.loads(strip_code_fences(text))
    usage = resp_obj.get("usage", {})
    in_tok = int(usage.get("input_tokens", 0))
    out_tok = int(usage.get("output_tokens", 0))
    cost = (in_tok * INPUT_USD_PER_M + out_tok * OUTPUT_USD_PER_M) / 1_000_000.0

    parsed["backend_name"] = f"anthropic:{MODEL}"
    parsed["input_tokens"] = in_tok
    parsed["output_tokens"] = out_tok
    parsed["compilation_cost_usd"] = round(cost, 6)
    print(json.dumps(parsed))


if __name__ == "__main__":
    main()
