import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  ChevronDownIcon,
  DatabaseIcon,
  LayersIcon,
  PlayIcon,
  ShieldCheckIcon,
  TriangleAlertIcon,
} from "lucide-react";

import { ErrorState } from "@/components/shared/error-state";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { DatasetPicker } from "@/features/benchmark/components/DatasetPicker";
import { ProgressPanel } from "@/features/benchmark/components/ProgressPanel";
import { ResultsPanel } from "@/features/benchmark/components/ResultsPanel";
import { NumberField, Section, Toggle } from "@/features/benchmark/components/primitives";
import { useBenchmarkJob } from "@/features/benchmark/hooks/use-benchmark-job";
import { getBenchmarkDatasets } from "@/lib/api/real-benchmark";

const DEFAULT_RERANKER = "cross-encoder/ms-marco-MiniLM-L-6-v2";

/**
 * BEIR: public datasets with published relevance judgments, so scores are
 * automatic and comparable with published baselines. Index / Score / Batch are
 * actions on one page rather than separate tabs.
 */
export function StandardBenchmarkPanel() {
  const datasetsQuery = useQuery({
    queryKey: ["benchmark", "datasets"],
    queryFn: getBenchmarkDatasets,
  });
  const job = useBenchmarkJob();

  const [dataset, setDataset] = useState("");
  const [topK, setTopK] = useState(10);
  const [queries, setQueries] = useState(50);
  const [docs, setDocs] = useState(0);
  const [extractWorkers, setExtractWorkers] = useState(2);
  const [embedWorkers, setEmbedWorkers] = useState(8);
  const [storeWorkers, setStoreWorkers] = useState(1);
  const [useReranker, setUseReranker] = useState(false);
  const [rerankerModel, setRerankerModel] = useState(DEFAULT_RERANKER);
  const [force, setForce] = useState(false);

  const datasets = datasetsQuery.data?.datasets ?? [];
  // Derived rather than synced via an effect: `dataset` holds only an explicit
  // user choice, and the first dataset stands in until one is made.
  const effectiveDataset = dataset || datasets[0]?.name || "";
  const selected = datasets.find((d) => d.name === effectiveDataset) ?? null;

  if (datasetsQuery.isError) {
    return (
      <div className="flex flex-1 items-center justify-center py-12">
        <ErrorState
          className="max-w-md"
          title="Benchmark backend unavailable"
          description="Couldn't reach the benchmark endpoints. Make sure the backend is running with OMNIFILE_ENABLE_BENCHMARK=1."
        />
      </div>
    );
  }

  const running = job.isRunning;
  const common = { docs, force, extractWorkers, embedWorkers, storeWorkers };
  const scoreOpts = { queries, topK, useReranker, rerankerModel };
  const results = job.result?.result.results;
  const manifest = job.result?.result.manifest;

  return (
    <div className="flex flex-col gap-3">
      <div className="flex items-start gap-2 rounded-lg border border-border/60 bg-muted/30 px-3 py-2 text-xs">
        <ShieldCheckIcon className="mt-0.5 size-3.5 shrink-0 text-primary" aria-hidden="true" />
        <p className="text-muted-foreground">
          Isolated from your library: each dataset uses its own database
          {selected && <> (<code className="font-mono text-foreground">{selected.dbName}</code>)</>}{" "}
          and storage directory. Your app database
          {datasetsQuery.data && (
            <>
              {" "}
              (<code className="font-mono text-foreground">{datasetsQuery.data.productDatabase}</code>)
            </>
          )}{" "}
          is never modified.
        </p>
      </div>

      <Section step={1} title="Dataset" description="Public BEIR corpora, each in its own database">
        {datasetsQuery.isLoading ? (
          <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {[0, 1, 2].map((i) => (
              <Skeleton key={i} className="h-[92px] rounded-md" />
            ))}
          </div>
        ) : (
          <DatasetPicker
            datasets={datasets}
            selected={effectiveDataset}
            onSelect={setDataset}
            disabled={running}
          />
        )}
      </Section>

      <Section
        step={2}
        title="Configuration"
        description="What to evaluate, and how much of it"
      >
        <fieldset className="min-w-0" disabled={running}>
          <legend className="mb-2 text-[0.68rem] font-semibold tracking-wide text-muted-foreground uppercase">
            Evaluation
          </legend>
          <div className="grid grid-cols-3 gap-2 sm:max-w-md">
            <NumberField id="bench-topk" label="top_k" value={topK} min={1} max={100}
              onChange={setTopK} hint="Results per query" />
            <NumberField id="bench-queries" label="Queries" value={queries}
              onChange={setQueries} hint="0 = all judged" />
            <NumberField id="bench-docs" label="Docs" value={docs}
              onChange={setDocs} hint="0 = full corpus" />
          </div>
        </fieldset>

        {/* Worker counts tune throughput, not what gets measured -- they never
            change a score. Collapsed behind the same disclosure Settings uses
            for its own advanced fields, so a first run shows only the controls
            that affect the result. */}
        <details className="group mt-4">
          <summary className="flex w-fit cursor-pointer items-center gap-1.5 text-[0.68rem] font-semibold tracking-wide text-muted-foreground uppercase">
            <ChevronDownIcon
              className="size-3.5 transition-transform group-open:rotate-180"
              aria-hidden="true"
            />
            Advanced · pipeline workers
          </summary>
          <fieldset className="mt-3 min-w-0" disabled={running}>
            <div className="grid grid-cols-3 gap-2 sm:max-w-md">
              <NumberField id="bench-extract" label="Extract" value={extractWorkers} min={1} max={16}
                onChange={setExtractWorkers} hint="Parse threads" />
              <NumberField id="bench-embed" label="Embed" value={embedWorkers} min={1} max={16}
                onChange={setEmbedWorkers} hint="Usually the bottleneck" />
              <NumberField id="bench-store" label="Store" value={storeWorkers} min={1} max={16}
                onChange={setStoreWorkers} hint="DB writers" />
            </div>
            <p className="mt-2 text-xs text-muted-foreground">
              Affects indexing speed only — scores are identical at any setting.
            </p>
          </fieldset>
        </details>

        <div className="mt-4 grid gap-2 sm:grid-cols-2">
          <Toggle
            label="Cross-encoder reranker"
            description="Re-scores a wider pool. Slower, usually better."
            enabled={useReranker}
            onToggle={() => setUseReranker((v) => !v)}
            disabled={running}
          />
          <Toggle
            label="Force re-index"
            description="Rebuild even if already indexed."
            enabled={force}
            onToggle={() => setForce((v) => !v)}
            disabled={running}
          />
        </div>

        {queries === 0 && (
          <p className="mt-2 flex items-start gap-1.5 rounded-md bg-warning/10 px-3 py-2 text-xs text-warning">
            <TriangleAlertIcon className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
            <span>
              <strong className="font-semibold">Queries = 0</strong> scores every judged query
              (~2,000 across all datasets, ×3 strategies ≈ 6,000 searches)
              {useReranker && " with a cross-encoder pass on each"} — expect many minutes. Set a
              sample size like 50 for a quick run.
            </span>
          </p>
        )}

        {useReranker && (
          <div className="mt-2 flex flex-col gap-1">
            <Label htmlFor="bench-reranker" className="text-xs font-medium text-foreground">
              Reranker model
            </Label>
            <Input
              id="bench-reranker"
              value={rerankerModel}
              disabled={running}
              onChange={(e) => setRerankerModel(e.target.value)}
              className="h-8 font-mono text-xs"
            />
          </div>
        )}
      </Section>

      <Section step={3} title="Run" description="Index builds the corpus; Score evaluates it">
        <div className="flex flex-wrap items-center gap-2">
          <Button
            disabled={running || !selected}
            onClick={() => job.start({ operation: "index", dataset: effectiveDataset, ...common })}
          >
            <DatabaseIcon aria-hidden="true" />
            Index
          </Button>
          <Button
            variant="secondary"
            disabled={running || !selected?.indexed}
            onClick={() => job.start({ operation: "score", dataset: effectiveDataset, ...scoreOpts })}
          >
            <PlayIcon aria-hidden="true" />
            Score
          </Button>
          <span aria-hidden="true" className="mx-1 h-5 w-px bg-border" />
          <Button
            variant="outline"
            disabled={running}
            onClick={() => job.start({ operation: "batch", ...common, ...scoreOpts })}
          >
            <LayersIcon aria-hidden="true" />
            Batch all datasets
          </Button>
        </div>
        {selected && !selected.indexed && (
          <p className="mt-2 text-xs text-muted-foreground">
            <span className="font-medium text-foreground">{selected.name}</span> isn't indexed yet —
            run Index first, or use Batch to do everything.
          </p>
        )}
      </Section>

      {job.status && (
        <Section step={4} title="Progress">
          <ProgressPanel status={job.status} />
        </Section>
      )}

      {(manifest || results) && (
        <Section step={5} title="Results">
          <ResultsPanel result={job.result!} />
        </Section>
      )}
    </div>
  );
}
