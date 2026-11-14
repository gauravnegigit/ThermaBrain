import argparse
import json
import os
from pathlib import Path
from typing import Any
import time
import re

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

def source_ids(row: dict[str, Any]) -> set[str]:
    value = next((row[k] for k in ("source_chunk_ids", "source", "source_sessions") if row.get(k)), [])
    if isinstance(value, str):
        return {x.strip() for x in value.split(";") if x.strip()}
    if isinstance(value, list):
        return {str(x).strip() for x in value if str(x).strip()}
    return set()


def build_store():
    if not os.getenv("PINECONE_API_KEY"):
        raise RuntimeError("PINECONE_API_KEY missing in ThermaBrain/.env")
    setting = os.getenv("Embeddings_model", "LOCAL").strip().upper()
    if setting == "GEMINI":
        from langchain_google_genai import GoogleGenerativeAIEmbeddings
        key = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
        if not key:
            raise RuntimeError("GEMINI embeddings need GOOGLE_API_KEY or GEMINI_API_KEY")
        embeddings = GoogleGenerativeAIEmbeddings(
            model=os.getenv("EMBEDDING_MODEL", "gemini-embedding-001"),
            output_dimensionality=int(os.getenv("EMBEDDING_DIMENSION", "1536")),
            google_api_key=key,
        )
        default_index = "fde-sop-index-gemini"
    elif setting == "LOCAL":
        from langchain_huggingface import HuggingFaceEmbeddings
        embeddings = HuggingFaceEmbeddings(
            model_name=os.getenv("Local_Embedding_Model", "BAAI/bge-m3"),
            model_kwargs={"device": "cpu"},
        )
        default_index = "fde-sop-index-local"
    else:
        raise ValueError("Embeddings_model must be LOCAL or GEMINI")
    from langchain_pinecone import PineconeVectorStore
    index = os.getenv("PINECONE_INDEX_NAME", default_index)
    return PineconeVectorStore(index_name=index, embedding=embeddings), index, setting


def doc_id(doc: Any) -> str | None:
    if getattr(doc, "id", None):
        return str(doc.id)
    metadata = getattr(doc, "metadata", {}) or {}
    for key in ("chunk_id", "id", "_id"):
        if metadata.get(key):
            return str(metadata[key])
    return None


def make_judge():
    from deepeval.models import GeminiModel
    key = os.getenv("DEEPEVAL_GOOGLE_API_KEY") or os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
    if not key:
        raise RuntimeError("DeepEval judge needs DEEPEVAL_GOOGLE_API_KEY, GOOGLE_API_KEY, or GEMINI_API_KEY")
    return GeminiModel(model=os.getenv("DEEPEVAL_GEMINI_MODEL", "gemini-2.5-flash"), api_key=key, temperature=0)

LAST_JUDGE_CALL = 0.0

def score_metric(metric, test_case):
    global LAST_JUDGE_CALL

    min_interval = float(
        os.getenv("DEEPEVAL_MIN_INTERVAL_SECONDS", "13")
    )

    max_retries = 6

    for attempt in range(max_retries):
        # Enforce minimum interval between metric evaluations
        elapsed = time.monotonic() - LAST_JUDGE_CALL

        if elapsed < min_interval:
            time.sleep(min_interval - elapsed)

        try:
            metric.measure(test_case)
            LAST_JUDGE_CALL = time.monotonic()

            return {
                "score": float(metric.score),
                "passed": bool(metric.success),
                "reason": str(metric.reason or "")
            }

        except Exception as exc:
            error = str(exc).lower()

            is_rate_limit = any(
                term in error
                for term in [
                    "rate limit",
                    "429",
                    "resource_exhausted",
                    "quota exceeded",
                    "requests per minute"
                ]
            )

            if not is_rate_limit:
                raise

            match = re.search(
                r"retry in\s+([\d.]+)\s*s",
                error
            )

            if match:
                wait = float(match.group(1)) + 2
            else:
                wait = min(13 * (2 ** attempt), 90)

            print(
                f"\nGemini rate limit reached. "
                f"Retrying in {wait:.1f} seconds "
                f"({attempt + 1}/{max_retries})"
            )

            time.sleep(wait)
            LAST_JUDGE_CALL = time.monotonic()

    raise RuntimeError(
        "Gemini rate limit persisted after maximum retries."
    )


def main():
    from deepeval.metrics import ContextualRelevancyMetric, ContextualPrecisionMetric, ContextualRecallMetric
    from deepeval.test_case import LLMTestCase

    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", default="data/goldens/retriever_goldens.json")
    parser.add_argument("--top-k", type=int, default=2)
    parser.add_argument("--output", default="data/evaluation_results/retriever_deepeval.json")
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()
    if args.top_k < 1:
        parser.error("--top-k must be >= 1")
    dataset = Path(args.dataset) 
    if not dataset.is_absolute():
        dataset = ROOT / dataset
    cases = json.loads(dataset.read_text(encoding="utf-8"))
    if not isinstance(cases, list) or not cases:
        raise ValueError("Retriever golden must be a non-empty JSON array")
    if args.limit > 0:
        cases = cases[:args.limit]

    store, index_name, embedding_setting = build_store()
    judge = make_judge()
    rows = []
    hit_vals, mrr_vals, precision_vals, recall_vals = [], [], [], []

    for i, row in enumerate(cases, 1):
        query = str(row.get("query", "")).strip()
        expected = source_ids(row)
        if not query or not expected:
            raise ValueError(f"Golden row {row.get('id', i)} needs query and source chunk IDs")
        docs_scores = store.similarity_search_with_score(query, k=args.top_k)
        docs = [doc for doc, _ in docs_scores]
        retrieved = [doc_id(d) for d in docs]
        retrieved_clean = [x for x in retrieved if x]
        retrieved_context = [str(d.page_content) for d in docs if getattr(d, "page_content", "").strip()]
        matched = len(set(retrieved_clean) & expected)
        ranks = [rank for rank, cid in enumerate(retrieved, 1) if cid and cid in expected]
        hit = matched > 0
        p_at_k = matched / args.top_k
        r_at_k = matched / len(expected)
        rr = 1 / ranks[0] if ranks else 0.0
        hit_vals.append(int(hit)); precision_vals.append(p_at_k); recall_vals.append(r_at_k); mrr_vals.append(rr)

        test_case = LLMTestCase(
            input=query,
            actual_output="\n\n".join(retrieved_context) or "No text content was returned by the retriever.",
            retrieval_context=retrieved_context,
            expected_output=str(row.get("expected_output") or row.get("ideal_answer") or "").strip() or None,
        )
        metrics = {
            "contextual_relevancy": score_metric(ContextualRelevancyMetric(model=judge, threshold=0.7, include_reason=True), test_case)
        }
        # These two metrics require reference answer text. Chunk IDs alone are not a valid reference answer.
        if test_case.expected_output:
            metrics["contextual_precision"] = score_metric(ContextualPrecisionMetric(model=judge, threshold=0.7, include_reason=True), test_case)
            metrics["contextual_recall"] = score_metric(ContextualRecallMetric(model=judge, threshold=0.7, include_reason=True), test_case)

        rows.append({
            "id": row.get("id"), "query": query,
            "expected_chunk_ids": sorted(expected), "retrieved_chunk_ids": retrieved,
            "hit_at_k": hit, "precision_at_k": p_at_k, "recall_at_k": r_at_k, "reciprocal_rank": rr,
            "deepeval": metrics,
        })
        print(f"[{i}/{len(cases)}] {row.get('id', i)} | hit={hit} | contextual_relevancy={metrics['contextual_relevancy']['score']:.3f}")

    total = len(rows)
    output = {
        "dataset": str(dataset), "pinecone_index": index_name, "embedding_setting": embedding_setting,
        "top_k": args.top_k, "total_queries": total,
        "hit_rate_at_k": sum(hit_vals) / total, "mrr_at_k": sum(mrr_vals) / total,
        "mean_precision_at_k": sum(precision_vals) / total, "mean_recall_at_k": sum(recall_vals) / total,
        "mean_deepeval_contextual_relevancy": sum(r["deepeval"]["contextual_relevancy"]["score"] for r in rows) / total,
        "results": rows,
        "note": "Contextual precision/recall run only where ideal_answer or expected_output is present. Exact chunk-ID scores remain separate from DeepEval semantic scores.",
    }
    out = Path(args.output); out = out if out.is_absolute() else ROOT / out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n=== RETRIEVER EVALUATION ===")
    for key in ("hit_rate_at_k", "mrr_at_k", "mean_precision_at_k", "mean_recall_at_k", "mean_deepeval_contextual_relevancy"):
        print(f"{key}: {output[key]:.4f}")
    print(f"Saved: {out}")


if __name__ == "__main__":
    main()

