"""Synthetic local Ollama smoke/latency probe. Does not load private profile data."""
import json
import os
import statistics
import time
from pydantic import BaseModel, Field
from .model_client import available_models, structured, embed_texts, cosine


class Skills(BaseModel):
    skills: list[str] = Field(min_length=1, max_length=5)


def run():
    settings = {"ollama_model": os.getenv("OLLAMA_MODEL", "qwen3:4b"),
                "ollama_embedding_model": os.getenv("OLLAMA_EMBEDDING_MODEL", "bge-m3")}
    report = {"status": "failed", "models": settings, "samples": []}
    try:
        names = available_models()
        for name in settings.values():
            if name not in names and name + ":latest" not in names:
                raise ValueError("Required local model is not installed")
        repetitions = max(1, min(5, int(os.getenv("BENCHMARK_REPETITIONS", "3"))))
        for _ in range(repetitions):
            start = time.monotonic()
            result, metrics = structured(Skills, "Extract only explicit technical skill names.",
                                         {"description": "Build a React user interface using Node.js APIs."}, settings)
            elapsed = time.monotonic() - start
            normalized = {s.casefold() for s in result.skills}
            if not {"react", "node.js"}.issubset(normalized):
                raise ValueError("Synthetic structured extraction failed")
            start_embed = time.monotonic()
            a, b = embed_texts(["React and Node.js", "React and Node.js"], settings)
            embed_ms = (time.monotonic() - start_embed) * 1000
            if len(a) != 1024 or len(b) != 1024 or cosine(a, b) < .99:
                raise ValueError("Embedding dimension or consistency failed")
            report["samples"].append({"chat_ms": round(elapsed * 1000), "embedding_ms": round(embed_ms),
                "output_tokens": metrics.get("output_tokens"), "embedding_dimensions": len(a)})
        report["chat_median_ms"] = round(statistics.median(x["chat_ms"] for x in report["samples"]))
        report["embedding_median_ms"] = round(statistics.median(x["embedding_ms"] for x in report["samples"]))
        report["status"] = "passed"
    except Exception as exc:
        report["failure_type"] = type(exc).__name__
        report["reason"] = str(exc)[:200] if isinstance(exc, ValueError) else "Local model smoke test failed"
    print(json.dumps(report, indent=2))
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(run())
