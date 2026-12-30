from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")


def discover_dataset(folder: Path) -> Path:
    found = []
    for path in sorted(folder.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if isinstance(data, list) and data and isinstance(data[0], dict) and "query" in data[0] and "ideal_context" in data[0]:
            found.append(path)
    if len(found) != 1:
        raise RuntimeError("Could not uniquely identify generator golden JSON. Pass --dataset. Matches: " + str(found))
    return found[0]


def build_generation_llm():
    provider = os.getenv("Agent_llm", "GEMINI").strip().upper()
    if provider == "GEMINI":
        from langchain_google_genai import ChatGoogleGenerativeAI
        key = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
        if not key:
            raise RuntimeError("Agent_llm=GEMINI requires GOOGLE_API_KEY or GEMINI_API_KEY")
        return ChatGoogleGenerativeAI(
            model=os.getenv("GEMINI_MODEL", "gemini-2.5-flash"),
            temperature=0,
            google_api_key=key,
        ), provider
    if provider == "DEEPSEEK":
        from langchain_openai import ChatOpenAI
        key = os.getenv("DEEPSEEK_API_KEY")
        if not key:
            raise RuntimeError("Agent_llm=DEEPSEEK requires DEEPSEEK_API_KEY")
        return ChatOpenAI(
            model=os.getenv("DEEPSEEK_MODEL", "deepseek-chat"), api_key=key,
            base_url=os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com"), temperature=0,
        ), provider
    if provider == "OLLAMA":
        from langchain_community.chat_models import ChatOllama
        return ChatOllama(model=os.getenv("OLLAMA_MODEL", "qwen2.5:7b"), temperature=0), provider
    raise ValueError("Agent_llm must be GEMINI, DEEPSEEK, or OLLAMA")


def build_judge():
    from deepeval.models import GeminiModel
    key = os.getenv("DEEPEVAL_GOOGLE_API_KEY") or os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
    if not key:
        raise RuntimeError("DeepEval judge needs DEEPEVAL_GOOGLE_API_KEY, GOOGLE_API_KEY, or GEMINI_API_KEY")
    return GeminiModel(model=os.getenv("DEEPEVAL_GEMINI_MODEL", "gemini-2.5-flash"), api_key=key, temperature=0)


def content_to_text(content: Any) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(content_to_text(x) for x in content)
    if isinstance(content, dict):
        return str(content.get("text", ""))
    return str(content)


def role_instructions(role: str) -> str:
    if role == "driver":
        return ("Use plain language for a truck driver. Be brief and action-oriented. Put the safest immediate action first. "
                "Do not claim access to live telemetry. Never instruct the driver to use the app while driving.")
    return ("Write for a fleet/logistics manager. Be concise and operationally useful. State the applicable SOP rule and action. "
            "Do not invent telemetry, weather, vehicle status, or other facts.")


def generate_answer(llm, query: str, contexts: list[str], role: str) -> str:
    from langchain_core.messages import HumanMessage, SystemMessage
    delay = float(os.getenv("EVAL_REQUEST_DELAY_SECONDS", "1"))
    if delay > 0:
        time.sleep(delay)
    system = (
        "You are ThermaBrain's SOP answer-generation component. Answer using only the supplied SOP context. "
        "Do not invent thresholds, actions, time limits, or facts. If context is insufficient, say what is missing. "
        "Do not claim to query SQL, Pinecone, weather, or live vehicle telemetry. " + role_instructions(role)
    )
    prompt = f"SOP CONTEXT:\n{'\n\n---\n\n'.join(contexts)}\n\nUSER QUESTION:\n{query}\n\nAnswer only."
    response = llm.invoke([SystemMessage(content=system), HumanMessage(content=prompt)])
    return content_to_text(response.content).strip()


def measure(metric, test_case):
    metric.measure(test_case)
    return {"score": float(metric.score), "passed": bool(metric.success), "reason": str(metric.reason or "")}


def main():
    from deepeval.metrics import FaithfulnessMetric, AnswerRelevancyMetric, GEval
    from deepeval.test_case import LLMTestCase, LLMTestCaseParams

    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", default=None)
    parser.add_argument("--output", default="evaluation_results/generator_deepeval.json")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--role", choices=("manager", "driver"), default="manager")
    args = parser.parse_args()
    dataset = Path(args.dataset) if args.dataset else discover_dataset(ROOT / "data" / "goldens")
    if not dataset.is_absolute():
        dataset = ROOT / dataset
    cases = json.loads(dataset.read_text(encoding="utf-8"))
    if not isinstance(cases, list) or not cases:
        raise ValueError("Generator golden must be a non-empty JSON array")
    if args.limit > 0:
        cases = cases[:args.limit]

    for i, row in enumerate(cases, 1):
        if not row.get("query") or not isinstance(row.get("ideal_context"), list) or not row["ideal_context"]:
            raise ValueError(f"Golden row {row.get('id', i)} needs query and non-empty ideal_context array")

    generation_llm, provider = build_generation_llm()
    judge = build_judge()
    results = []
    for i, row in enumerate(cases, 1):
        contexts = [str(x) for x in row["ideal_context"] if str(x).strip()]
        print(f"[{i}/{len(cases)}] Generating {row.get('id', i)} ...")
        answer = generate_answer(generation_llm, str(row["query"]), contexts, args.role)
        test_case = LLMTestCase(
            input=str(row["query"]),
            actual_output=answer,
            retrieval_context=contexts,
            expected_output=str(row.get("ideal_answer") or "").strip() or None,
        )
        scores = {
            "faithfulness": measure(FaithfulnessMetric(model=judge, threshold=0.7, include_reason=True), test_case),
            "answer_relevancy": measure(AnswerRelevancyMetric(model=judge, threshold=0.7, include_reason=True), test_case),
        }
        # GEval correctness is meaningful only when an independently written ideal answer exists.
        if test_case.expected_output:
            correctness = GEval(
                name="Answer Correctness",
                criteria=("Assess whether the actual answer is materially correct and covers the key facts in the expected answer. "
                          "Allow harmless wording differences. Penalize incorrect thresholds, missing critical actions, and unsupported additions."),
                evaluation_params=[LLMTestCaseParams.INPUT, LLMTestCaseParams.ACTUAL_OUTPUT, LLMTestCaseParams.EXPECTED_OUTPUT],
                model=judge, threshold=0.7, include_reason=True,
            )
            scores["answer_correctness"] = measure(correctness, test_case)

        results.append({
            "id": row.get("id"), "query": row["query"], "ideal_context": contexts,
            "ideal_answer": test_case.expected_output, "generated_answer": answer, "deepeval": scores,
        })
        print("  " + " | ".join(f"{name}={data['score']:.3f}" for name, data in scores.items()))

    def mean(metric_name):
        vals = [r["deepeval"][metric_name]["score"] for r in results if metric_name in r["deepeval"]]
        return sum(vals) / len(vals) if vals else None

    output = {
        "dataset": str(dataset), "generation_provider": provider,
        "generation_model": os.getenv("GEMINI_MODEL" if provider == "GEMINI" else "DEEPSEEK_MODEL" if provider == "DEEPSEEK" else "OLLAMA_MODEL", "default"),
        "judge_provider": "Gemini / DeepEval", "judge_model": os.getenv("DEEPEVAL_GEMINI_MODEL", "gemini-2.5-flash"),
        "response_role": args.role, "evaluation_mode": "oracle_context_generator_only", "total_queries": len(results),
        "mean_faithfulness": mean("faithfulness"), "mean_answer_relevancy": mean("answer_relevancy"),
        "mean_answer_correctness": mean("answer_correctness"), "results": results,
        "limitations": [
            "The generator receives ideal_context directly; Pinecone retrieval is bypassed.",
            "Correctness is measured only for records containing ideal_answer.",
            "DeepEval scores are LLM-as-judge estimates; manually inspect low scores and reasons.",
            "This evaluates answer generation, not the complete LangGraph tool-calling workflow.",
        ],
    }
    out = Path(args.output); out = out if out.is_absolute() else ROOT / out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n=== GENERATOR EVALUATION ===")
    print(f"Faithfulness: {output['mean_faithfulness']:.3f}")
    print(f"Answer relevancy: {output['mean_answer_relevancy']:.3f}")
    if output["mean_answer_correctness"] is not None:
        print(f"Answer correctness: {output['mean_answer_correctness']:.3f}")
    print(f"Saved: {out}")


if __name__ == "__main__":
    main()
