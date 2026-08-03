import { useCallback, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  BotIcon,
  DownloadIcon,
  PlayIcon,
  SparklesIcon,
  ShieldCheckIcon,
  XIcon,
} from "lucide-react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { EvalMetrics } from "@/features/benchmark/corpus/EvalMetrics";
import { JudgingPanel } from "@/features/benchmark/corpus/JudgingPanel";
import { ProjectPanel } from "@/features/benchmark/corpus/ProjectPanel";
import { QueryReview } from "@/features/benchmark/corpus/QueryReview";
import { ProgressPanel } from "@/features/benchmark/components/ProgressPanel";
import { NumberField, Section } from "@/features/benchmark/components/primitives";
import { useBenchmarkJob } from "@/features/benchmark/hooks/use-benchmark-job";
import { cancelBenchmarkJob } from "@/lib/api/real-benchmark";
import {
  addEvalQuery,
  autoJudge,
  buildEvalCorpus,
  createEvalProject,
  deleteEvalProject,
  deleteEvalQuery,
  fetchEvalExport,
  generateEvalQueries,
  getEvalMetrics,
  getJudgingQueue,
  judgeEvalResult,
  listEvalProjects,
  listEvalQueries,
  runEvalRetrieval,
  updateEvalQuery,
} from "@/lib/api/real-corpus-eval";
import { platform } from "@/lib/platform";

/**
 * Retrieval evaluation on the user's OWN documents, as a guided sequence:
 * corpus -> generate queries -> review -> retrieve -> judge -> metrics.
 *
 * Long steps (indexing, generation, retrieval) run as background jobs and are
 * polled through the same status contract the BEIR side uses, so progress,
 * ETA and completion notifications all behave identically.
 */
export function CorpusEvalPanel() {
  const queryClient = useQueryClient();
  const [projectId, setProjectId] = useState<string | null>(null);
  const [queryCount, setQueryCount] = useState(20);
  const [topK, setTopK] = useState(10);

  // Anything a finished job changed on the server (project status, queries,
  // captured results, metrics) is refetched when it settles.
  const refresh = useCallback(() => {
    void queryClient.invalidateQueries({ queryKey: ["eval"] });
  }, [queryClient]);

  const job = useBenchmarkJob({ onSettled: refresh });

  const projects = useQuery({ queryKey: ["eval", "projects"], queryFn: listEvalProjects });
  const selected = projects.data?.find((p) => p.id === projectId) ?? null;

  const queries = useQuery({
    queryKey: ["eval", "queries", projectId],
    queryFn: () => listEvalQueries(projectId as string),
    enabled: !!projectId,
  });

  const judging = useQuery({
    queryKey: ["eval", "judging", projectId],
    queryFn: () => getJudgingQueue(projectId as string),
    enabled: !!projectId && (selected?.strategiesRun.length ?? 0) > 0,
  });

  const metrics = useQuery({
    queryKey: ["eval", "metrics", projectId],
    queryFn: () => getEvalMetrics(projectId as string),
    enabled: !!projectId && (selected?.strategiesRun.length ?? 0) > 0,
  });

  const create = useMutation({
    mutationFn: ({ name, paths }: { name: string; paths: string[] }) =>
      createEvalProject(name, paths),
    onSuccess: (project) => {
      setProjectId(project.id);
      refresh();
      toast.success("Evaluation created", { description: "Build the corpus to continue." });
    },
    onError: (e: Error) => toast.error(e.message),
  });

  const remove = useMutation({
    mutationFn: deleteEvalProject,
    onSuccess: () => {
      setProjectId(null);
      refresh();
    },
  });

  const judge = useMutation({
    mutationFn: (v: { queryId: string; vectorId: string; label: "relevant" | "not_relevant" | "highly_relevant" }) =>
      judgeEvalResult(projectId as string, v.queryId, v.vectorId, v.label),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["eval", "judging", projectId] });
      void queryClient.invalidateQueries({ queryKey: ["eval", "metrics", projectId] });
    },
    onError: (e: Error) => toast.error("Couldn't save that judgment", { description: e.message }),
  });

  const editQuery = useMutation({
    mutationFn: (v: { id: string; text: string }) =>
      updateEvalQuery(projectId as string, v.id, v.text),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["eval", "queries", projectId] }),
  });
  const removeQuery = useMutation({
    mutationFn: (id: string) => deleteEvalQuery(projectId as string, id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["eval", "queries", projectId] }),
  });
  const newQuery = useMutation({
    mutationFn: (text: string) => addEvalQuery(projectId as string, text),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["eval", "queries", projectId] }),
  });

  // Long steps: start the job, then let the shared poller drive progress,
  // notifications and the post-completion refresh.
  async function startJob(start: () => Promise<{ jobId: string }>) {
    try {
      const { jobId } = await start();
      job.adopt(jobId);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Could not start the job.");
    }
  }

  const running = job.isRunning;
  const busy = running || create.isPending || remove.isPending;

  async function exportAs(format: "json" | "csv") {
    if (!projectId) return;
    try {
      const contents = await fetchEvalExport(projectId, format);
      const saved = await platform.saveFile({
        suggestedName: `${selected?.name ?? projectId}.${format}`,
        contents,
        mimeType: format === "csv" ? "text/csv" : "application/json",
      });
      if (saved) toast.success(`Exported ${format.toUpperCase()}`);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Export failed.");
    }
  }

  return (
    <div className="flex flex-col gap-3">
      <div className="flex items-start gap-2 rounded-lg border border-border/60 bg-muted/30 px-3 py-2 text-xs">
        <ShieldCheckIcon className="mt-0.5 size-3.5 shrink-0 text-primary" aria-hidden="true" />
        <p className="text-muted-foreground">
          Each evaluation indexes its files into its own database
          {selected && <> (<code className="font-mono text-foreground">{selected.dbName}</code>)</>}, so
          retrieval is scoped to exactly the corpus being measured and your Library index is
          untouched.
        </p>
      </div>

      <ProjectPanel
        projects={projects.data ?? []}
        selectedId={projectId}
        onSelect={setProjectId}
        onCreate={(name, paths) => create.mutate({ name, paths })}
        onDelete={(id) => remove.mutate(id)}
        busy={busy}
      />

      {selected && (
        <>
          <Section
            step={2}
            title="Build & generate"
            description="Index the corpus, then write queries from its actual content"
          >
            <div className="flex flex-wrap items-end gap-3">
              <Button
                disabled={busy}
                onClick={() => startJob(() => buildEvalCorpus(selected.id))}
              >
                Build corpus
              </Button>
              <div className="w-32">
                <NumberField
                  id="eval-count"
                  label="Queries to generate"
                  value={queryCount}
                  min={1}
                  max={200}
                  onChange={setQueryCount}
                  disabled={busy}
                />
              </div>
              <Button
                variant="secondary"
                disabled={busy || selected.status === "created"}
                onClick={() =>
                  startJob(() => generateEvalQueries(selected.id, queryCount))
                }
              >
                <SparklesIcon aria-hidden="true" />
                Generate queries
              </Button>
            </div>
            {selected.status === "created" && (
              <p className="mt-2 text-xs text-muted-foreground">
                Build the corpus first — queries are written from its indexed content.
              </p>
            )}
          </Section>

          <Section
            step={3}
            title="Queries"
            description={`${queries.data?.length ?? 0} in this evaluation — edit or remove any before running`}
          >
            <QueryReview
              queries={queries.data ?? []}
              onEdit={(id, text) => editQuery.mutate({ id, text })}
              onDelete={(id) => removeQuery.mutate(id)}
              onAdd={(text) => newQuery.mutate(text)}
              disabled={busy}
            />
          </Section>

          <Section
            step={4}
            title="Retrieve"
            description="Runs dense, sparse and hybrid — all scored from one set of judgments"
          >
            <div className="flex flex-wrap items-end gap-3">
              <div className="w-28">
                <NumberField
                  id="eval-topk"
                  label="top_k"
                  value={topK}
                  min={1}
                  max={50}
                  onChange={setTopK}
                  disabled={busy}
                />
              </div>
              <Button
                disabled={busy || (queries.data?.length ?? 0) === 0}
                onClick={() => startJob(() => runEvalRetrieval(selected.id, topK))}
              >
                <PlayIcon aria-hidden="true" />
                Run retrieval
              </Button>
            </div>
          </Section>

          {job.status && (
            <Section title="Progress">
              <ProgressPanel status={job.status} />
            </Section>
          )}

          <Section
            step={5}
            title="Judge results"
            description="Your labels are what the metrics are computed from"
            actions={
              running && job.status?.operation === "auto-judge" ? (
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => job.jobId && void cancelBenchmarkJob(job.jobId)}
                  disabled={job.status?.cancelled}
                >
                  <XIcon aria-hidden="true" />
                  {job.status?.cancelled ? "Stopping…" : "Cancel"}
                </Button>
              ) : (
                <Button
                  size="sm"
                  variant="outline"
                  disabled={busy || (selected.strategiesRun.length ?? 0) === 0}
                  onClick={() => startJob(() => autoJudge(selected.id))}
                >
                  <BotIcon aria-hidden="true" />
                  Auto Judge
                </Button>
              )
            }
          >
            {/* Auto Judge produces SUGGESTIONS. Saying so next to the control
                keeps the user from reading a full progress bar as a finished
                evaluation. */}
            <p className="mb-3 text-xs text-muted-foreground">
              <span className="font-medium text-foreground">Auto Judge</span> labels unjudged
              results with an LLM as suggestions — every one stays editable, and your own
              labels are never overwritten.
            </p>
            <JudgingPanel
              queries={judging.data ?? []}
              disabled={busy}
              onJudge={(queryId, vectorId, label) => judge.mutate({ queryId, vectorId, label })}
            />
          </Section>

          <Section
            step={6}
            title="Metrics"
            actions={
              metrics.data ? (
                <div className="flex gap-1.5">
                  <Button size="sm" variant="outline" onClick={() => exportAs("json")}>
                    <DownloadIcon aria-hidden="true" />
                    JSON
                  </Button>
                  <Button size="sm" variant="outline" onClick={() => exportAs("csv")}>
                    <DownloadIcon aria-hidden="true" />
                    CSV
                  </Button>
                </div>
              ) : undefined
            }
          >
            {metrics.data ? (
              <EvalMetrics metrics={metrics.data} />
            ) : (
              <p className="text-sm text-muted-foreground">
                Run retrieval to produce metrics.
              </p>
            )}
          </Section>
        </>
      )}
    </div>
  );
}
