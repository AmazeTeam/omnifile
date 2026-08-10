import { useQuery } from "@tanstack/react-query";

import { Button } from "@/components/ui/button";
import { Disclosure, DisclosureContent, DisclosureTrigger } from "@/components/ui/disclosure";
import { StatusBadge } from "@/components/shared/status-badge";
import { getRecommendations, type ModelRole } from "@/lib/api/real-ollama";

/**
 * Collapsible, placed right under a role's Ollama model field -- contextual
 * to what it's recommending a value for, not a separate page. Fetched once
 * per role per mount (machine spec doesn't change mid-session).
 */
export function MachineRecommendations({
  modelRole,
  onPick,
}: {
  modelRole: ModelRole;
  onPick: (model: string) => void;
}) {
  const { data, isLoading } = useQuery({
    queryKey: ["ollama-recommendations", modelRole],
    queryFn: () => getRecommendations(modelRole),
  });

  if (isLoading || !data) return null;

  return (
    <Disclosure>
      <DisclosureTrigger className="text-[11px] font-medium text-muted-foreground hover:text-foreground">
        Recommended for this machine ({data.machine.totalRamGb} GB RAM, {data.machine.osName}{" "}
        {data.machine.cpuArch})
      </DisclosureTrigger>
      <DisclosureContent>
        <div className="mt-2 flex flex-col gap-1.5">
          {data.recommendations.length === 0 && (
            <p className="text-[11px] text-muted-foreground">
              No catalog entry fits this machine's RAM yet.
            </p>
          )}
          {data.recommendations.map((r) => (
            <div key={r.model} className="flex items-center justify-between gap-2 text-[11px]">
              <div className="flex min-w-0 items-center gap-1.5">
                <span className="font-medium">{r.model}</span>
                <span className="shrink-0 text-muted-foreground">~{r.approxSizeGb} GB</span>
                {r.installed && (
                  <StatusBadge tone="success" className="shrink-0">
                    Installed
                  </StatusBadge>
                )}
              </div>
              <Button size="sm" variant="ghost" className="h-6 px-2" onClick={() => onPick(r.model)}>
                Use this
              </Button>
            </div>
          ))}
        </div>
      </DisclosureContent>
    </Disclosure>
  );
}
