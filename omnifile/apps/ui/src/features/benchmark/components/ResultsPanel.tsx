import { DownloadIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import { ResultsTable } from "@/features/benchmark/components/ResultsTable";
import { Stat } from "@/features/benchmark/components/primitives";
import { benchmarkExportUrl, type BenchmarkResult } from "@/lib/api/real-benchmark";

/**
 * Results for one completed run: a headline metric row per dataset, the full
 * per-strategy table, and the run's provenance (what configuration produced
 * these numbers) so a result is reproducible and comparable later.
 */
export function ResultsPanel({ result }: { result: BenchmarkResult }) {
  const results = result.result.results;
  const manifest = result.result.manifest;
  const provenance = result.provenance;

  if (manifest) {
    return (
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        <Stat label="Documents" value={String(manifest.n_docs ?? "—")} tone="accent" />
        <Stat label="Dimension" value={String(manifest.dimension ?? "—")} />
        <Stat
          label="Elapsed"
          value={
            typeof manifest.elapsed_seconds === "number"
              ? `${manifest.elapsed_seconds.toFixed(1)}s`
              : "—"
          }
        />
        <Stat label="Database" value={String(manifest.db_name ?? "—")} />
      </div>
    );
  }

  if (!results) return null;

  return (
    <div className="flex flex-col gap-4">
      {Object.entries(results).map(([name, res]) => {
        const hybrid = res.reports.hybrid;
        return (
          <div key={name} className="flex flex-col gap-2">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <h3 className="text-sm font-semibold text-foreground">{name}</h3>
              <span className="text-xs text-muted-foreground">
                {res.queries} queries · {res.docs.toLocaleString()} docs
                {res.use_reranker && " · reranked"}
              </span>
            </div>

            {/* Headline numbers first -- the table below has the full detail,
                but hybrid nDCG is the number people actually compare. */}
            {hybrid && (
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                <Stat label={`Hybrid nDCG@${res.top_k}`} value={hybrid.ndcg.toFixed(4)} tone="accent" />
                <Stat label="Recall" value={hybrid.recall.toFixed(4)} />
                <Stat label="MRR" value={hybrid.mrr.toFixed(4)} />
                <Stat label="p50 latency" value={`${hybrid.p50.toFixed(0)} ms`} />
              </div>
            )}

            <ResultsTable result={res} />
          </div>
        );
      })}

      <div className="rounded-md border border-border/50 bg-background/60 p-3">
        <p className="mb-2 text-xs font-medium text-foreground">Run configuration</p>
        <dl className="grid gap-x-6 gap-y-1 text-[0.7rem] text-muted-foreground sm:grid-cols-2">
          <Detail k="Embedding model" v={provenance.embeddingModel.split("/").pop() ?? ""} />
          <Detail k="top_k" v={String(provenance.topK)} />
          <Detail
            k="Reranker"
            v={provenance.useReranker ? (provenance.rerankerModel?.split("/").pop() ?? "on") : "off"}
          />
          <Detail
            k="Chunking"
            v={`${provenance.chunkConfig.chunkSize} / ${provenance.chunkConfig.chunkOverlap}`}
          />
          <Detail
            k="Hybrid (dense/sparse/RRF k)"
            v={`${provenance.retrievalConfig.denseWeight} / ${provenance.retrievalConfig.sparseWeight} / ${provenance.retrievalConfig.rrfK}`}
          />
          <Detail k="Git commit" v={provenance.gitCommit ?? "unknown"} />
          <Detail k="Run at" v={new Date(provenance.timestamp).toLocaleString()} />
        </dl>

        <div className="mt-3 flex gap-2">
          <Button size="sm" variant="outline" asChild>
            <a href={benchmarkExportUrl(result.jobId, "json")} download>
              <DownloadIcon aria-hidden="true" />
              JSON
            </a>
          </Button>
          {results && (
            <Button size="sm" variant="outline" asChild>
              <a href={benchmarkExportUrl(result.jobId, "csv")} download>
                <DownloadIcon aria-hidden="true" />
                CSV
              </a>
            </Button>
          )}
        </div>
      </div>
    </div>
  );
}

function Detail({ k, v }: { k: string; v: string }) {
  return (
    <div className="flex justify-between gap-3 border-b border-border/30 py-0.5 last:border-0">
      <dt className="shrink-0">{k}</dt>
      <dd className="truncate text-right font-mono text-foreground/80">{v}</dd>
    </div>
  );
}
