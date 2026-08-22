import { useQuery, useQueryClient } from "@tanstack/react-query";
import { DownloadIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";
import { StatusBadge } from "@/components/shared/status-badge";
import {
  getLocalModelPullStatus,
  listLocalModels,
  pullLocalModel,
} from "@/lib/api/real-local-models";

/**
 * Sits under the embedding Model field when provider is "local"
 * (sentence-transformers/HuggingFace) -- says whether the typed model is
 * already cached, and if not, offers to pull it with a live progress bar.
 * Mirrors OllamaModelPicker exactly (same polling pattern, same states);
 * the only difference is which registry backs it -- Hugging Face Hub
 * instead of Ollama's own (routes/local_models.py vs routes/ollama.py).
 */
export function LocalModelPicker({ model }: { model: string }) {
  const queryClient = useQueryClient();

  const modelsQuery = useQuery({
    queryKey: ["local-models"],
    queryFn: listLocalModels,
    enabled: !!model,
  });

  const trimmed = model.trim();
  const installed =
    !!trimmed && (modelsQuery.data?.models ?? []).some((m) => m.name === trimmed);

  const pullQuery = useQuery({
    queryKey: ["local-model-pull-status", trimmed],
    queryFn: () => getLocalModelPullStatus(trimmed),
    enabled: false, // only ever started explicitly, right after a pull begins
    retry: false,
    refetchInterval: (query) => (query.state.data && !query.state.data.done ? 1500 : false),
  });

  async function startDownload() {
    await pullLocalModel(trimmed);
    await pullQuery.refetch();
  }

  // Once a pull finishes, the installed-models list is stale until refetched
  // -- re-check it so the "not installed" banner clears without a reload.
  if (pullQuery.data?.done && !pullQuery.data.error) {
    void queryClient.invalidateQueries({ queryKey: ["local-models"] });
  }

  if (!trimmed || modelsQuery.isLoading) return null;

  if (installed) {
    return (
      <StatusBadge tone="success" className="w-fit">
        Installed
      </StatusBadge>
    );
  }

  if (pullQuery.data && !pullQuery.data.done) {
    return (
      <div className="flex flex-col gap-1">
        <div className="flex items-center gap-2">
          <Progress value={pullQuery.data.fraction * 100} className="h-1.5 w-32" />
          <span className="text-[11px] text-muted-foreground">{pullQuery.data.status}</span>
        </div>
      </div>
    );
  }

  if (pullQuery.data?.error) {
    return (
      <div className="flex items-center gap-2">
        <StatusBadge tone="danger">Download failed</StatusBadge>
        <span className="text-[11px] text-destructive">{pullQuery.data.error}</span>
        <Button size="sm" variant="outline" onClick={() => void startDownload()}>
          Retry
        </Button>
      </div>
    );
  }

  return (
    <div className="flex items-center gap-2">
      <StatusBadge tone="warning">Not installed</StatusBadge>
      <Button size="sm" variant="outline" onClick={() => void startDownload()}>
        <DownloadIcon className="size-3.5" />
        Download
      </Button>
    </div>
  );
}
