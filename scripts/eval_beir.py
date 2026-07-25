"""
Retrieval benchmark against BEIR (thin CLI over omnifile.modules.benchmark.service).

The same logic backs the Streamlit UI (e2e/views/benchmark.py). Indexing and
scoring are separate steps so an expensive index is built once and scored many
times:

    python scripts/eval_beir.py index --dataset scifact --embed-workers 8
    python scripts/eval_beir.py score --dataset scifact          # seconds, repeatable
    python scripts/eval_beir.py run   --dataset nfcorpus         # index then score

Each dataset gets its OWN PostgreSQL database `omnifile_beir_<dataset>` (auto-created)
and its own artifacts under data/beir/<dataset>/ -- isolated from the test database.
`score` is read-only; `index` refuses to overwrite without --force.

Requires the eval extra:  pip install -e ".[eval]"
"""
from __future__ import annotations

import argparse
import os
import statistics

from omnifile.config.env import load_local_env
from omnifile.config.worker import WorkerConfig
from omnifile.modules.benchmark import service


def _require_base_url() -> str:
    load_local_env()
    url = os.environ.get("METADATA_DATABASE_URL")
    if not url:
        raise SystemExit("METADATA_DATABASE_URL is not set (see .env.example).")
    return url


def _build_embedder():
    from omnifile.modules.embedding.infrastructure.local_embedding import (
        LocalEmbeddingService,
    )

    return LocalEmbeddingService(WorkerConfig().embedding_model_name)


def _datasets_arg(args) -> list[str]:
    return [n.strip() for n in args.dataset.split(",") if n.strip()]


def _print_table(result: dict) -> None:
    top_k = result["top_k"]
    header = (f"{'strategy':<10}{'nDCG@' + str(top_k):>10}{'Recall@' + str(top_k):>12}"
              f"{'MRR':>8}{'p50 ms':>10}{'p95 ms':>10}")
    print(f"\n{result['dataset']}: {result['queries']} queries, {result['docs']} docs\n")
    print(header)
    print("-" * len(header))
    for name, r in result["reports"].items():
        print(f"{name:<10}{r['ndcg']:>10.4f}{r['recall']:>12.4f}"
              f"{r['mrr']:>8.4f}{r['p50']:>10.1f}{r['p95']:>10.1f}")


def cmd_index(args) -> None:
    base_url = _require_base_url()
    names = _datasets_arg(args)
    if not args.docs:
        minutes = sum(service.estimated_minutes(n, args.embed_workers) for n in names)
        if minutes >= service.LONG_RUN_WARNING_MINUTES:
            print(f"!! Estimated indexing time ~{minutes:.0f} min. "
                  "Raise --embed-workers or cap with --docs to shorten.\n")
    embedder = _build_embedder()
    for dataset in names:
        print(f"\n{'=' * 70}\nINDEX {dataset}\n{'=' * 70}")
        try:
            def _cb(done, total, dps, _d=dataset):
                print(f"\r  {done}/{total} docs ({dps:.2f}/s)", end="", flush=True)

            manifest = service.index_dataset(
                dataset, base_url=base_url, embedder=embedder, docs=args.docs,
                force=args.force, extract_workers=args.extract_workers,
                embed_workers=args.embed_workers, store_workers=args.store_workers,
                progress_cb=_cb,
            )
            print(f"\n  indexed {manifest['n_docs']} docs in "
                  f"{manifest['elapsed_seconds']:.1f}s "
                  f"({manifest['docs_per_sec']:.2f} docs/sec) -> {service.manifest_path(dataset)}")
        except service.IndexExistsError as exc:
            print(f"  {exc}")
            print("  (score reuses this index; it is never overwritten without --force.)")


def cmd_score(args) -> None:
    base_url = _require_base_url()
    embedder = _build_embedder()
    results = {}
    for dataset in _datasets_arg(args):
        print(f"\n{'=' * 70}\nSCORE {dataset}\n{'=' * 70}")
        try:
            results[dataset] = service.score_dataset(
                dataset, base_url=base_url, embedder=embedder,
                queries=args.queries, top_k=args.top_k,
            )
        except service.NotIndexedError as exc:
            print(f"  {exc} Run: python scripts/eval_beir.py index --dataset {dataset}")

    if not results:
        return

    print(f"\n{'=' * 70}\nRESULTS\n{'=' * 70}")
    for result in results.values():
        _print_table(result)

    if len(results) > 1:
        print(f"\nMean nDCG@{args.top_k} across {len(results)} datasets:\n")
        for strategy in ("dense", "sparse", "hybrid"):
            mean = statistics.fmean(r["reports"][strategy]["ndcg"] for r in results.values())
            print(f"  {strategy:<10}{mean:.4f}")

    if args.queries:
        print(f"\nNote: scored on a {args.queries}-query sample (unbiased but noisier). "
              "Use --queries 0 for the definitive number.")
    else:
        print("\nFull-query run: nDCG@10 is comparable to published BEIR baselines. If the\n"
              "sparse (BM25) score is far below the published BM25 baseline, suspect the\n"
              "tokeniser or BM25 parameters before concluding anything about hybrid.")


def cmd_run(args) -> None:
    cmd_index(args)
    cmd_score(args)


def cmd_batch(args) -> None:
    """Index (if needed) + score EVERY known dataset in one go, then optionally
    export all metrics as JSON/CSV. Reuses service.batch_run."""
    base_url = _require_base_url()
    embedder = _build_embedder()
    names = _datasets_arg(args) if args.dataset else None  # None -> all known datasets

    current = [""]

    def on_start(name):
        current[0] = name
        print(f"\n{'=' * 70}\nBATCH {name}\n{'=' * 70}")

    def on_index(done, total, dps):
        print(f"\r  index {current[0]}: {done}/{total} docs ({dps:.2f}/s)", end="", flush=True)

    def on_done(name, result, error):
        if error is not None:
            print(f"\n  !! {name} failed: {error}")
        else:
            print(f"\n  scored {name}: {result['queries']} queries, {result['docs']} docs")

    results = service.batch_run(
        base_url=base_url, embedder=embedder, datasets=names,
        docs=args.docs, queries=args.queries, top_k=args.top_k, force=args.force,
        extract_workers=args.extract_workers, embed_workers=args.embed_workers,
        store_workers=args.store_workers,
        index_progress_cb=on_index, on_dataset_start=on_start, on_dataset_done=on_done,
    )

    if not results:
        print("\nNo datasets scored.")
        return

    print(f"\n{'=' * 70}\nBATCH RESULTS\n{'=' * 70}")
    for result in results.values():
        _print_table(result)

    if len(results) > 1:
        print(f"\nMean nDCG@{args.top_k} across {len(results)} datasets:\n")
        for strategy in ("dense", "sparse", "hybrid"):
            mean = statistics.fmean(r["reports"][strategy]["ndcg"] for r in results.values())
            print(f"  {strategy:<10}{mean:.4f}")

    if args.export:
        from pathlib import Path

        out = Path(args.export)
        text = service.results_to_csv(results) if out.suffix.lower() == ".csv" \
            else service.results_to_json(results)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        print(f"\nExported all metrics -> {out}")


def cmd_list(_args) -> None:
    print(f"{'dataset':<12}{'~docs':>8}{'~index time':>14}  indexed  note")
    print("-" * 82)
    for row in service.list_datasets():
        minutes = service.estimated_minutes(row["name"])
        flag = "yes" if row["indexed"] else "no"
        print(f"{row['name']:<12}{row['docs']:>8,}{minutes:>12.0f} m  {flag:>7}  {row['note']}")
    print("\nEstimates assume one worker per stage; raise --embed-workers to go faster.")
    print("Any BEIR name works via --dataset; larger sets just have no estimate here.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark retrieval against BEIR.")
    sub = parser.add_subparsers(dest="command", required=True)

    def add_common(p):
        p.add_argument("--dataset", default="scifact", help="comma-separated dataset name(s)")

    def add_index_args(p):
        p.add_argument("--docs", type=int, default=0, help="0 = full corpus")
        p.add_argument("--force", action="store_true", help="re-index even if present")
        p.add_argument("--extract-workers", type=int, default=1)
        p.add_argument("--embed-workers", type=int, default=1)
        p.add_argument("--store-workers", type=int, default=1)

    def add_score_args(p):
        p.add_argument("--queries", type=int, default=50, help="0 = all judged queries")
        p.add_argument("--top-k", type=int, default=10)

    p_index = sub.add_parser("index", help="build the persistent index for a dataset")
    add_common(p_index)
    add_index_args(p_index)
    p_index.set_defaults(func=cmd_index)

    p_score = sub.add_parser("score", help="score a previously-built index (read-only)")
    add_common(p_score)
    add_score_args(p_score)
    p_score.set_defaults(func=cmd_score)

    p_run = sub.add_parser("run", help="index then score in one go")
    add_common(p_run)
    add_index_args(p_run)
    add_score_args(p_run)
    p_run.set_defaults(func=cmd_run)

    p_batch = sub.add_parser(
        "batch", help="index (if needed) + score EVERY known dataset, then export"
    )
    # --dataset optional here: omit it to run all known datasets.
    p_batch.add_argument("--dataset", default="", help="comma-separated subset (default: all known)")
    add_index_args(p_batch)
    add_score_args(p_batch)
    p_batch.add_argument("--export", default="", metavar="PATH",
                         help="write all metrics to PATH (.csv -> CSV, else JSON)")
    p_batch.set_defaults(func=cmd_batch)

    sub.add_parser("list", help="list known datasets").set_defaults(func=cmd_list)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
