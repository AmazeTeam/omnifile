import { Stat } from "@/features/benchmark/components/primitives";
import type { EvalMetrics as Metrics } from "@/lib/api/real-corpus-eval";

/**
 * Step 6: the numbers. Every strategy is scored from the SAME judgments (they
 * label a chunk against a query, independent of which retriever found it), so
 * this table is the direct dense-vs-sparse-vs-hybrid comparison for the user's
 * own corpus at no extra labelling cost.
 */
export function EvalMetrics({ metrics }: { metrics: Metrics }) {
  const strategies = Object.keys(metrics.strategies ?? {}).sort();
  const coverage = metrics.coverage;
  const ks = metrics.k_values ?? [];

  if (strategies.length === 0) {
    return (
      <p className="text-sm text-muted-foreground">
        No results captured yet — run retrieval to produce metrics.
      </p>
    );
  }

  const judgedPercent = Math.round((coverage.judged_fraction || 0) * 100);

  return (
    <div className="flex flex-col gap-3">
      {/* Confidence first: a score built mostly on auto-judged labels is a
          baseline, not a verdict -- say so before showing the numbers. */}
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        <Stat label="Queries judged" value={`${coverage.judged_queries}/${coverage.total_queries}`} />
        <Stat label="Results judged" value={`${coverage.judged_results}/${coverage.retrieved_results}`} tone="accent" />
        <Stat label="Confirmed by you" value={String(coverage.human_judged_results)} />
        <Stat label="Auto (from generation)" value={String(coverage.auto_judged_results)} />
      </div>

      {coverage.auto_judged_results > coverage.human_judged_results && (
        <p className="rounded-md bg-warning/10 px-3 py-2 text-xs text-warning">
          Most labels are auto-seeded from query generation ({judgedPercent}% of results judged
          overall). Treat these as a baseline and confirm results above to firm them up.
        </p>
      )}

      {coverage.queries_without_relevant > 0 && (
        <p className="rounded-md bg-muted/50 px-3 py-2 text-xs text-muted-foreground">
          {coverage.queries_without_relevant} judged{" "}
          {coverage.queries_without_relevant === 1 ? "query has" : "queries have"} no relevant
          result — either retrieval genuinely missed, or those queries need review.
        </p>
      )}

      <div className="overflow-x-auto rounded-lg border border-border/60">
        <table className="w-full border-collapse text-sm">
          <thead>
            <tr className="border-b border-border/60 bg-muted/40 text-left">
              <th className="px-3 py-2 font-medium text-muted-foreground">Strategy</th>
              {ks.map((k) => (
                <th key={`n${k}`} className="px-3 py-2 text-right font-medium text-muted-foreground">
                  nDCG@{k}
                </th>
              ))}
              {ks.map((k) => (
                <th key={`p${k}`} className="px-3 py-2 text-right font-medium text-muted-foreground">
                  P@{k}
                </th>
              ))}
              <th className="px-3 py-2 text-right font-medium text-muted-foreground">MRR</th>
            </tr>
          </thead>
          <tbody>
            {strategies.map((strategy) => {
              const block = metrics.strategies[strategy].overall;
              const isPrimary = strategy === metrics.primary_strategy;
              const cell = isPrimary
                ? "font-semibold text-foreground"
                : "text-muted-foreground";
              return (
                <tr key={strategy} className="border-b border-border/40 last:border-0">
                  <td className={`px-3 py-2 capitalize ${cell}`}>{strategy}</td>
                  {ks.map((k) => (
                    <td key={`n${k}`} className={`px-3 py-2 text-right font-mono tabular-nums ${cell}`}>
                      {(block.ndcg_at_k[String(k)] ?? 0).toFixed(4)}
                    </td>
                  ))}
                  {ks.map((k) => (
                    <td key={`p${k}`} className={`px-3 py-2 text-right font-mono tabular-nums ${cell}`}>
                      {(block.precision_at_k[String(k)] ?? 0).toFixed(4)}
                    </td>
                  ))}
                  <td className={`px-3 py-2 text-right font-mono tabular-nums ${cell}`}>
                    {block.mrr.toFixed(4)}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
