import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  DatabaseIcon,
  FlaskConicalIcon,
  LayersIcon,
  PlayIcon,
  ShieldCheckIcon,
  TriangleAlertIcon,
} from "lucide-react";

import { EmptyState } from "@/components/shared/empty-state";
import { ErrorState } from "@/components/shared/error-state";
import { StatusBadge } from "@/components/shared/status-badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { DatasetPicker } from "@/features/benchmark/components/DatasetPicker";
import { ProgressPanel } from "@/features/benchmark/components/ProgressPanel";
import { ResultsPanel } from "@/features/benchmark/components/ResultsPanel";
import {
  NumberField,
  Section,
  Toggle,
} from "@/features/benchmark/components/primitives";
import { useBenchmarkJob } from "@/features/benchmark/hooks/use-benchmark-job";
import { getBenchmarkDatasets } from "@/lib/api/real-benchmark";
import { useBackendModeStore } from "@/lib/api/backend-mode";

const DEFAULT_RERANKER = "cross-encoder/ms-marco-MiniLM-L-6-v2";

export function BenchmarkPage() {
  const cloudModeEnabled = useBackendModeStore((s) => s.cloudModeEnabled);

  const datasetsQuery = useQuery({
    queryKey: ["benchmark", "datasets"],
    queryFn: getBenchmarkDatasets,
    enabled: !cloudModeEnabled,
  });

  const job = useBenchmarkJob();

  // Evaluation parameters
  const [dataset, setDataset] = useState("");
  const [topK, setTopK] = useState(10);
  const [queries, setQueries] = useState(50);
  const [docs, setDocs] = useState(0);
  // Worker parameters -- every stage of the indexing pipeline is configurable.
  const [extractWorkers, setExtractWorkers] = useState(2);
  const [embedWorkers, setEmbedWorkers] = useState(8);
  const [storeWorkers, setStoreWorkers] = useState(1);
  // Options
  const [useReranker, setUseReranker] = useState(false);
  const [rerankerModel, setRerankerModel] = useState(DEFAULT_RERANKER);
  const [force, setForce] = useState(false);

  const datasets = datasetsQuery.data?.datasets ?? [];
  // Derived, not synced via an effect: `dataset` holds only an explicit user
  // choice, and the first dataset stands in until one is made. Mirroring the
  // default into state with useEffect would trigger a second render pass for
  // no benefit (react-hooks/set-state-in-effect).
  const effectiveDataset = dataset || datasets[0]?.name || "";
  const selected = datasets.find((d) => d.name === effectiveDataset) ?? null;

  if (cloudModeEnabled) {
    return (
      <div className="flex h-full items-center justify-center p-6">
        <EmptyState
          className="max-w-md"
          title="Benchmark is a Desktop-mode tool"
          description="The BEIR benchmark runs against the local backend and its own isolated databases. Switch to Desktop mode in Settings to use it."
        />
      </div>
    );
  }

  if (datasetsQuery.isError) {
    return (
      <div className="flex h-full items-center justify-center p-6">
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

  return (
    <div className="flex h-full flex-col overflow-y-auto">
      {/* Header — sticky so the run state stays visible while scrolling
          through configuration and results. */}
      <header className="sticky top-0 z-10 flex items-center justify-between gap-3 border-b border-border/60 bg-background/95 px-6 py-3 backdrop-blur">
        <div className="flex items-center gap-2.5">
          <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-primary/10 text-primary">
            <FlaskConicalIcon className="size-4" aria-hidden="true" />
          </span>
          <div>
            <h1 className="text-sm font-semibold text-foreground">Retrieval Benchmark</h1>
            <p className="text-xs text-muted-foreground">
              BEIR evaluation · test mode
            </p>
          </div>
        </div>
        {job.status && (
          <StatusBadge
            tone={
              job.status.status === "error"
                ? "danger"
                : job.status.status === "done"
                  ? "success"
                  : "brand"
            }
            pulse={running}
          >
            {running ? job.status.phase : job.status.status}
          </StatusBadge>
        )}
      </header>

      <div className="flex flex-col gap-3 p-6">
        {/* Isolation notice — states plainly that benchmarking cannot touch
            the user's own indexed data. */}
        <div className="flex items-start gap-2 rounded-lg border border-border/60 bg-muted/30 px-3 py-2 text-xs">
          <ShieldCheckIcon className="mt-0.5 size-3.5 shrink-0 text-primary" aria-hidden="true" />
          <p className="text-muted-foreground">
            Isolated from your library: each dataset uses its own database
            {selected && (
              <> (<code className="font-mono text-foreground">{selected.dbName}</code>)</>
            )}{" "}
            and storage directory. Your app database
            {datasetsQuery.data && (
              <> (<code className="font-mono text-foreground">{datasetsQuery.data.productDatabase}</code>)</>
            )}{" "}
            is never modified.
          </p>
        </div>

        {/* 1 — Dataset */}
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

        {/* 2 — Configuration */}
        <Section
          step={2}
          title="Configuration"
          description="Evaluation parameters and indexing pipeline workers"
        >
          <div className="grid gap-4 lg:grid-cols-2">
            <fieldset className="min-w-0" disabled={running}>
              <legend className="mb-2 text-[0.68rem] font-semibold tracking-wide text-muted-foreground uppercase">
                Evaluation
              </legend>
              <div className="grid grid-cols-3 gap-2">
                <NumberField
                  id="bench-topk"
                  label="top_k"
                  value={topK}
                  min={1}
                  max={100}
                  onChange={setTopK}
                  hint="Results per query"
                />
                <NumberField
                  id="bench-queries"
                  label="Queries"
                  value={queries}
                  onChange={setQueries}
                  hint="0 = all judged"
                />
                <NumberField
                  id="bench-docs"
                  label="Docs"
                  value={docs}
                  onChange={setDocs}
                  hint="0 = full corpus"
                />
              </div>
            </fieldset>

            <fieldset className="min-w-0" disabled={running}>
              <legend className="mb-2 text-[0.68rem] font-semibold tracking-wide text-muted-foreground uppercase">
                Pipeline workers
              </legend>
              <div className="grid grid-cols-3 gap-2">
                <NumberField
                  id="bench-extract"
                  label="Extract"
                  value={extractWorkers}
                  min={1}
                  max={16}
                  onChange={setExtractWorkers}
                  hint="Parse threads"
                />
                <NumberField
                  id="bench-embed"
                  label="Embed"
                  value={embedWorkers}
                  min={1}
                  max={16}
                  onChange={setEmbedWorkers}
                  hint="Usually the bottleneck"
                />
                <NumberField
                  id="bench-store"
                  label="Store"
                  value={storeWorkers}
                  min={1}
                  max={16}
                  onChange={setStoreWorkers}
                  hint="DB writers"
                />
              </div>
            </fieldset>
          </div>

          <div className="mt-3 grid gap-2 sm:grid-cols-2">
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

          {/* Cost warning: `queries = 0` means EVERY judged query (arguana
              alone has 1,406), each scored under all three strategies -- and
              the reranker adds a cross-encoder pass per search. That
              combination runs for many minutes, so say so before it starts
              rather than letting it look like a hang. */}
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

          {/* Progressive disclosure: the model field only matters once the
              reranker is on, so it appears with it rather than always. */}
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

        {/* 3 — Actions */}
        <Section step={3} title="Run" description="Index builds the corpus; Score evaluates it">
          <div className="flex flex-wrap items-center gap-2">
            <Button
              disabled={running || !selected}
              onClick={() =>
                job.start({ operation: "index", dataset: effectiveDataset, ...common })
              }
            >
              <DatabaseIcon aria-hidden="true" />
              Index
            </Button>
            <Button
              variant="secondary"
              disabled={running || !selected?.indexed}
              onClick={() =>
                job.start({ operation: "score", dataset: effectiveDataset, ...scoreOpts })
              }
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
              <span className="font-medium text-foreground">{selected.name}</span> isn't indexed yet
              — run Index first, or use Batch to do everything.
            </p>
          )}
        </Section>

        {/* 4 — Progress */}
        {job.status && (
          <Section step={4} title="Progress">
            <ProgressPanel status={job.status} />
          </Section>
        )}

        {/* 5 — Results */}
        {job.result && (
          <Section step={5} title="Results">
            <ResultsPanel result={job.result} />
          </Section>
        )}
      </div>
    </div>
  );
}
