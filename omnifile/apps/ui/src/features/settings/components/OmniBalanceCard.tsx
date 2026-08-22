import { useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Progress } from "@/components/ui/progress";
import { Skeleton } from "@/components/ui/skeleton";
import { StatusBadge, type StatusTone } from "@/components/shared/status-badge";
import { useLicenseStatus } from "@/features/settings/hooks/use-license-status";
import { activateLicense } from "@/lib/api/real-license";

/** Below this fraction of the balance remaining, the badge switches to a
 * warning -- early enough to redeem a top-up before indexing actually
 * starts getting rejected with "Insufficient Omni allowance". */
const LOW_BALANCE_THRESHOLD = 0.1;

function balanceTone(limit: number, remaining: number): { tone: StatusTone; label: string } {
  if (limit <= 0) return { tone: "neutral", label: "No balance yet" };
  if (remaining <= 0) return { tone: "danger", label: "No Omnis remaining" };
  if (remaining / limit < LOW_BALANCE_THRESHOLD) return { tone: "warning", label: "Low balance" };
  return { tone: "success", label: "Active" };
}

/**
 * Omni balance: how much indexing capacity is left, plus a place to redeem
 * a license key. Both modes -- desktop's apps/api and cloud's
 * apps/api_cloud each answer GET/POST /license/* against their own
 * database (no user-supplied scope), same wire shape via
 * apps/api_shared/wire.py's LicenseStatusOut, same reasoning the AI section
 * gives for being one shared component instead of two. See
 * docs/task - omni accounting.md and docs/SETTINGS_ARCHITECTURE.md.
 */
export function OmniBalanceCard() {
  const { balance, isLoading, refresh } = useLicenseStatus(true);
  const [key, setKey] = useState("");
  const [redeeming, setRedeeming] = useState(false);

  async function redeem() {
    const trimmed = key.trim();
    if (!trimmed) return;
    setRedeeming(true);
    try {
      const next = await activateLicense(trimmed);
      await refresh();
      toast.success("License redeemed", {
        description: `Balance is now ${next.omniLimit.toLocaleString()} Omnis.`,
      });
    } catch (err) {
      toast.error("Couldn't redeem license key", {
        description: err instanceof Error ? err.message : String(err),
      });
    } finally {
      // Cleared either way, success or failure: a rejected key (already
      // redeemed, malformed, ...) is never worth resubmitting as-is, so
      // there's nothing gained by leaving it sitting in the box -- same
      // reasoning the success path already had, just applied consistently.
      setKey("");
      setRedeeming(false);
    }
  }

  if (isLoading || !balance) {
    return <Skeleton className="h-24 w-full rounded-lg" />;
  }

  const { tone, label } = balanceTone(balance.omniLimit, balance.omnisRemaining);
  const consumedPct =
    balance.omniLimit > 0
      ? Math.min(100, (balance.omnisConsumed / balance.omniLimit) * 100)
      : 0;

  return (
    <div className="flex flex-col gap-4">
      <div className="rounded-lg border border-border/60 px-4 py-3">
        <div className="flex items-center justify-between">
          <p className="text-sm font-medium text-foreground">
            {balance.omnisRemaining.toLocaleString()} Omnis remaining
          </p>
          <StatusBadge tone={tone}>{label}</StatusBadge>
        </div>
        <Progress value={consumedPct} className="mt-2.5" />
        <div className="mt-1.5 flex items-center justify-between text-xs text-muted-foreground">
          <span>{balance.omnisConsumed.toLocaleString()} used</span>
          <span>{balance.omniLimit.toLocaleString()} total</span>
        </div>
      </div>

      <div className="flex items-center gap-2">
        <Input
          value={key}
          onChange={(e) => setKey(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") void redeem();
          }}
          placeholder="Paste a license key to redeem"
          disabled={redeeming}
          className="h-8 flex-1 text-sm"
          aria-label="License key"
        />
        <Button size="sm" onClick={() => void redeem()} disabled={redeeming || !key.trim()}>
          {redeeming ? "Redeeming…" : "Redeem"}
        </Button>
      </div>
    </div>
  );
}
