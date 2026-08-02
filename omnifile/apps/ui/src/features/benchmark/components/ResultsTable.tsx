import type { ScoreResult } from "@/lib/api/real-benchmark";

/** Metric columns in a fixed order, mirroring service.METRICS on the backend. */
const METRICS: { key: keyof ScoreResult["reports"][string]; label: (k: number) => string }[] = [
  { key: "ndcg", label: (k) => `nDCG@${k}` },
  { key: "recall", label: (k) => `Recall@${k}` },
  { key: "precision", label: (k) => `P@${k}` },
  { key: "hit_rate", label: () => "Hit Rate" },
  { key: "mrr", label: () => "MRR" },
  { key: "p50", label: () => "p50 ms" },
  { key: "p95", label: () => "p95 ms" },
];

const STRATEGIES = ["dense", "sparse", "hybrid"] as const;

function fmt(key: string, value: number): string {
  return key === "p50" || key === "p95" ? value.toFixed(1) : value.toFixed(4);
}

export function ResultsTable({ result }: { result: ScoreResult }) {
  const topK = result.top_k;
  return (
    <div className="overflow-x-auto rounded-lg border border-border/60">
      <table className="w-full border-collapse text-sm">
        <thead>
          <tr className="border-b border-border/60 bg-muted/40 text-left">
            <th className="px-3 py-2 font-medium text-muted-foreground">Strategy</th>
            {METRICS.map((m) => (
              <th key={m.key} className="px-3 py-2 text-right font-medium text-muted-foreground">
                {m.label(topK)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {STRATEGIES.map((strategy) => {
            const report = result.reports[strategy];
            if (!report) return null;
            const isHybrid = strategy === "hybrid";
            return (
              <tr
                key={strategy}
                className="border-b border-border/40 last:border-0"
              >
                <td className={`px-3 py-2 capitalize ${isHybrid ? "font-semibold text-foreground" : "text-muted-foreground"}`}>
                  {strategy}
                </td>
                {METRICS.map((m) => (
                  <td
                    key={m.key}
                    className={`px-3 py-2 text-right font-mono tabular-nums ${isHybrid ? "font-semibold text-foreground" : "text-muted-foreground"}`}
                  >
                    {fmt(m.key, report[m.key])}
                  </td>
                ))}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
