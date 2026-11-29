#!/usr/bin/env python3
"""Matched Feather 0.5B vs Qwen2.5-Coder 1.5B planning benchmark (same prompts, options, host)."""
from __future__ import annotations

import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from vektale.ollama_local import unload_model  # noqa: E402
from vektale.prompt_pipeline import PlanError, narration_issues, plan_prompt  # noqa: E402

PROMPTS = [
    "Explain how photosynthesis turns sunlight into food for plants.",
    "Explain how volcanoes erupt.",
    "Explain how a computer network sends a message.",
    "Explain why the moon has phases.",
    "Explain how rainbows form after rain.",
]
MODELS = sys.argv[1:] or ["feather-0.5b", "qwen2.5-coder:1.5b"]


def main() -> int:
    rows = []
    for model in MODELS:
        for prompt in PROMPTS:
            started = time.perf_counter()
            record = {"model": model, "prompt": prompt}
            try:
                result = plan_prompt(prompt, model=model, threads=2, timeout=240)
                plan = result.value
                words = [len(b["narration"].split()) for b in plan["beats"]]
                record.update(ok=True, repair_attempts=result.repair_attempts, beats=len(plan["beats"]),
                              total_words=sum(words), over_budget_beats=len(narration_issues(plan)),
                              title=plan["title"], narration=[b["narration"] for b in plan["beats"]])
            except (PlanError, RuntimeError, ValueError, OSError) as exc:
                record.update(ok=False, error=f"{type(exc).__name__}: {str(exc)[:200]}")
            record["seconds"] = round(time.perf_counter() - started, 2)
            rows.append(record)
            print(json.dumps({k: record[k] for k in record if k != "narration"}), flush=True)
        try:
            unload_model(model)
        except Exception:  # noqa: BLE001 - best-effort release between models
            pass
    summary = {}
    for model in MODELS:
        mine = [r for r in rows if r["model"] == model]
        ok = [r for r in mine if r["ok"]]
        summary[model] = {
            "valid_plans": f"{len(ok)}/{len(mine)}",
            "first_try_valid": sum(1 for r in ok if r["repair_attempts"] == 0),
            "median_seconds": statistics.median(r["seconds"] for r in mine),
            "mean_total_words": round(statistics.mean(r["total_words"] for r in ok), 1) if ok else None,
            "plans_with_over_budget_beats": sum(1 for r in ok if r["over_budget_beats"]),
        }
    out = ROOT / "outputs" / "reports" / "feather-vs-1.5b-benchmark.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"settings": {"threads": 2, "num_ctx": 2048, "num_predict": 512,
                                             "temperature_first_attempt": 0.1, "host": "Windows x86_64, 16 GB RAM, CPU"},
                               "summary": summary, "rows": rows}, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
