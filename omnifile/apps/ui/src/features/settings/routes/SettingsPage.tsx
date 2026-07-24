import { useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { useTheme } from "next-themes";
import { ChevronDownIcon } from "lucide-react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { ErrorState } from "@/components/shared/error-state";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { StatusBadge } from "@/components/shared/status-badge";
import {
  getSettings,
  testConnection,
  updateSettings,
  type Provider,
  type Settings,
} from "@/lib/api/real-settings";
import { useBackendHealth } from "@/lib/api/use-backend-health";
import { cn } from "@/lib/utils";

const OLLAMA_DEFAULT_MODEL = "llama3.1";
const OLLAMA_DEFAULT_BASE_URL = "http://localhost:11434/v1";
const GROQ_MODEL_PRESETS = ["llama-3.3-70b-versatile", "llama-3.1-8b-instant"];

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-[140px_1fr] items-center gap-3">
      <Label className="text-xs text-muted-foreground">{label}</Label>
      {children}
    </div>
  );
}

/**
 * Settings, grounded the same way Library was: GenerationConfig and
 * RetrievalConfig.default_top_k are the only values cheap to change live
 * (no embedding-model reload) -- POST /settings actually rebuilds the
 * running AnswerService, confirmed live (a lowered max-tokens visibly
 * truncated a real Ask answer). Embedding model, language, and a
 * Developer tier are all deliberately absent: none are backed by
 * anything real today (no i18n framework exists; the embedding model is
 * an operational decision, not a toggle; Developer Mode was never agreed
 * as a build target).
 */
export function SettingsPage() {
  const health = useBackendHealth();
  const backendDown = !health.isLoading && !health.data?.reachable;
  const { theme, setTheme } = useTheme();

  const { data, isLoading, refetch } = useQuery({
    queryKey: ["settings"],
    queryFn: getSettings,
    enabled: !backendDown,
  });

  // Adjusted during render (React's documented pattern for state derived
  // from a changing external value), not in an effect -- draft only needs
  // to reset when the query's `data` reference actually changes (initial
  // load, or a refetch after a failed save), never on every render.
  const [draft, setDraft] = useState<Settings | null>(null);
  const [lastSeenData, setLastSeenData] = useState<Settings | null | undefined>(undefined);
  if (data !== lastSeenData) {
    setLastSeenData(data);
    if (data) setDraft(data);
  }

  const [saving, setSaving] = useState(false);
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const [testResult, setTestResult] = useState<{ success: boolean; message: string } | null>(null);
  const [testing, setTesting] = useState(false);

  async function save(partial: Partial<Settings>) {
    if (!draft) return;
    const next = { ...draft, ...partial };
    setDraft(next);
    setSaving(true);
    try {
      const saved = await updateSettings(partial);
      setDraft(saved);
      setTestResult(null);
    } catch (err) {
      toast.error("Couldn't save settings", {
        description: err instanceof Error ? err.message : String(err),
      });
      void refetch();
    } finally {
      setSaving(false);
    }
  }

  function switchProvider(provider: Provider) {
    void save(
      provider === "ollama"
        ? { provider, model: OLLAMA_DEFAULT_MODEL, baseUrl: OLLAMA_DEFAULT_BASE_URL }
        : { provider, model: GROQ_MODEL_PRESETS[0], baseUrl: "https://api.groq.com/openai/v1" }
    );
  }

  async function runTestConnection() {
    setTesting(true);
    setTestResult(null);
    try {
      const result = await testConnection();
      setTestResult(result);
    } catch (err) {
      setTestResult({
        success: false,
        message: err instanceof Error ? err.message : "Test failed.",
      });
    } finally {
      setTesting(false);
    }
  }

  return (
    <div className="flex h-full flex-col">
      <div className="border-b border-border/60 px-6 py-3">
        <h1 className="text-sm font-medium text-foreground">Settings</h1>
      </div>

      <div className="flex-1 overflow-y-auto p-6">
        {backendDown ? (
          <ErrorState
            className="max-w-md"
            title="Backend unavailable"
            description="AI and retrieval settings need the backend -- appearance settings below still work offline."
          />
        ) : null}

        <section className="max-w-lg">
          <h2 className="mb-3 text-xs font-semibold tracking-wide text-muted-foreground uppercase">
            General
          </h2>
          <Field label="Theme">
            <Select value={theme} onValueChange={setTheme}>
              <SelectTrigger className="w-40">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="light">Light</SelectItem>
                <SelectItem value="dark">Dark</SelectItem>
                <SelectItem value="system">System</SelectItem>
              </SelectContent>
            </Select>
          </Field>
        </section>

        {!backendDown && (
          <section className="mt-8 max-w-lg">
            <h2 className="mb-3 text-xs font-semibold tracking-wide text-muted-foreground uppercase">
              AI
            </h2>

            {isLoading || !draft ? (
              <p className="text-sm text-muted-foreground">Loading current configuration…</p>
            ) : (
              <div className="flex flex-col gap-3">
                <Field label="Provider">
                  <Select value={draft.provider} onValueChange={switchProvider}>
                    <SelectTrigger className="w-40">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value="groq">Groq (cloud)</SelectItem>
                      <SelectItem value="ollama">Ollama (local)</SelectItem>
                    </SelectContent>
                  </Select>
                </Field>

                {draft.provider === "groq" && (
                  <Field label="API key">
                    <StatusBadge tone={draft.apiKeyPresent ? "success" : "danger"}>
                      {draft.apiKeyPresent ? "GROQ_API_KEY loaded" : "GROQ_API_KEY missing"}
                    </StatusBadge>
                  </Field>
                )}

                {draft.provider === "ollama" && (
                  <Field label="Base URL">
                    <Input
                      defaultValue={draft.baseUrl}
                      onBlur={(e) => void save({ baseUrl: e.target.value })}
                      className="h-8 text-sm"
                    />
                  </Field>
                )}

                <Field label="Model">
                  <Input
                    defaultValue={draft.model}
                    onBlur={(e) => void save({ model: e.target.value })}
                    list={draft.provider === "groq" ? "groq-model-presets" : undefined}
                    className="h-8 text-sm"
                  />
                  {draft.provider === "groq" && (
                    <datalist id="groq-model-presets">
                      {GROQ_MODEL_PRESETS.map((m) => (
                        <option key={m} value={m} />
                      ))}
                    </datalist>
                  )}
                </Field>

                <Field label="Temperature">
                  <Input
                    type="number"
                    min={0}
                    max={2}
                    step={0.1}
                    defaultValue={draft.temperature}
                    onBlur={(e) => void save({ temperature: Number(e.target.value) })}
                    className="h-8 w-24 text-sm"
                  />
                </Field>

                <div className="mt-1 flex items-center gap-3">
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => void runTestConnection()}
                    disabled={testing}
                  >
                    {testing ? "Testing…" : "Test connection"}
                  </Button>
                  {testResult && (
                    <span
                      className={cn(
                        "text-xs",
                        testResult.success ? "text-success" : "text-destructive"
                      )}
                    >
                      {testResult.message}
                    </span>
                  )}
                  {saving && <span className="text-xs text-muted-foreground">Saving…</span>}
                </div>
              </div>
            )}
          </section>
        )}

        {!backendDown && draft && (
          <section className="mt-8 max-w-lg">
            <button
              type="button"
              onClick={() => setAdvancedOpen((v) => !v)}
              aria-expanded={advancedOpen}
              className="flex items-center gap-1.5 text-xs font-semibold tracking-wide text-muted-foreground uppercase"
            >
              <ChevronDownIcon
                className={cn("size-3.5 transition-transform", advancedOpen && "rotate-180")}
                aria-hidden="true"
              />
              Advanced
            </button>
            {advancedOpen && (
              <div className="mt-3 flex flex-col gap-3">
                <Field label="Max answer tokens">
                  <Input
                    type="number"
                    min={1}
                    defaultValue={draft.maxTokens}
                    onBlur={(e) => void save({ maxTokens: Number(e.target.value) })}
                    className="h-8 w-28 text-sm"
                  />
                </Field>
                <Field label="Context budget">
                  <Input
                    type="number"
                    min={1}
                    defaultValue={draft.contextTokens}
                    onBlur={(e) => void save({ contextTokens: Number(e.target.value) })}
                    className="h-8 w-28 text-sm"
                  />
                </Field>
                <Field label="Default results">
                  <Input
                    type="number"
                    min={1}
                    max={100}
                    defaultValue={draft.defaultTopK}
                    onBlur={(e) => void save({ defaultTopK: Number(e.target.value) })}
                    className="h-8 w-28 text-sm"
                  />
                </Field>
              </div>
            )}
          </section>
        )}
      </div>
    </div>
  );
}
