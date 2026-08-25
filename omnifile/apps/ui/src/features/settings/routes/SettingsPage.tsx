import { useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { useTheme } from "next-themes";
import {
  CheckIcon,
  CircleAlertIcon,
  CheckCircle2Icon,
  InfoIcon,
  Loader2Icon,
  XCircleIcon,
} from "lucide-react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Disclosure, DisclosureContent, DisclosureTrigger } from "@/components/ui/disclosure";
import { ErrorState } from "@/components/shared/error-state";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { StatusBadge } from "@/components/shared/status-badge";
import { AccountStatus } from "@/features/settings/components/AccountStatus";
import { CloudModeToggle } from "@/features/settings/components/CloudModeToggle";
import { DriveConnectionCard } from "@/features/settings/components/DriveConnectionCard";
import { MachineRecommendations } from "@/features/settings/components/MachineRecommendations";
import { LocalModelPicker } from "@/features/settings/components/LocalModelPicker";
import { ModelCombobox } from "@/features/settings/components/ModelCombobox";
import { OllamaModelPicker } from "@/features/settings/components/OllamaModelPicker";
import { listOllamaModels } from "@/lib/api/real-ollama";
import { OmniBalanceCard } from "@/features/settings/components/OmniBalanceCard";
import { ZoomControl } from "@/features/settings/components/ZoomControl";
import { useCloudAccount } from "@/features/settings/hooks/use-cloud-account";
import {
  getEmbeddingSettings,
  getSettings,
  testConnection,
  updateEmbeddingSettings,
  updateSettings,
  type EmbeddingProvider,
  type EmbeddingSettings,
  type Provider,
  type SearchMode,
  type Settings,
} from "@/lib/api/real-settings";
import { useBackendModeStore } from "@/lib/api/backend-mode";
import { useBackendHealth } from "@/lib/api/use-backend-health";
import { useUIStore } from "@/state/ui-store";
import { INJECTION_DEMO_ENABLED } from "@/lib/injection-demo";
import { cn } from "@/lib/utils";

const OLLAMA_DEFAULT_MODEL = "llama3.1";
const OLLAMA_DEFAULT_BASE_URL = "http://localhost:11434/v1";
// llama-3.3-70b-versatile/llama-3.1-8b-instant were retired from Groq's
// production catalog -- a saved Settings value pointing at either now
// 404s ('model_not_found') on every Ask. GPT-OSS is Groq's current
// open-weight production tier; 20B is the faster/cheaper default, 120B
// the larger option. See docs/CHANGELOG.md, "Groq default LLM model
// retired (404 on llama-3.3-70b-versatile)".
const GROQ_MODEL_PRESETS = ["openai/gpt-oss-20b", "openai/gpt-oss-120b"];

// Matches ImageAnalysisConfig.for_ollama()/EmbeddingConfig.for_ollama()'s own
// defaults exactly -- see omnifile/config/image_analysis.py, embedding.py.
const OLLAMA_DEFAULT_VLM_MODEL = "qwen2.5vl";
const OLLAMA_DEFAULT_EMBEDDING_MODEL = "nomic-embed-text";
const GROQ_VLM_MODEL_PRESETS = ["qwen/qwen3.6-27b"];

type FieldKey =
  | "provider"
  | "baseUrl"
  | "model"
  | "temperature"
  | "maxTokens"
  | "contextTokens"
  | "defaultTopK"
  | "searchMode"
  | "rerankingEnabled"
  | "promptHardening"
  | "vlmProvider"
  | "vlmBaseUrl"
  | "vlmModel";

type FieldSaveStatus = "saving" | "success" | "error";

const FIELD_LABELS: Record<FieldKey, string> = {
  provider: "Provider",
  baseUrl: "Base URL",
  model: "Model",
  temperature: "Temperature",
  maxTokens: "Max answer tokens",
  contextTokens: "Context budget",
  defaultTopK: "Default results",
  searchMode: "Search mode",
  rerankingEnabled: "Reranking",
  promptHardening: "Prompt injection defences",
  vlmProvider: "Provider",
  vlmBaseUrl: "Base URL",
  vlmModel: "Model",
};

/** Bounds for the numeric fields, in one place so the input's own `min`/`max`,
 * the validation message and the helper text can never disagree.
 *
 * These are real constraints, not decoration: a context budget above the
 * model's window makes every subsequent Ask fail, and the field existed with
 * no visible bound at all -- nothing stopped a user typing 999999999 and
 * tabbing away. */
const NUMERIC_BOUNDS = {
  temperature: { min: 0, max: 2, label: "0–2" },
  maxTokens: { min: 1, max: 32000, label: "1–32,000" },
  contextTokens: { min: 256, max: 128000, label: "256–128,000" },
  defaultTopK: { min: 1, max: 100, label: "1–100" },
} as const;

type NumericFieldKey = keyof typeof NUMERIC_BOUNDS;

/** One entry per SearchStrategy value (modules/shared/schemas.py) -- label +
 * a one-line description of what it trades off, since "Dense"/"Sparse"
 * alone means nothing to someone who isn't already familiar with retrieval
 * terminology. */
const SEARCH_MODE_OPTIONS: { value: SearchMode; label: string; helper: string }[] = [
  {
    value: "hybrid",
    label: "Hybrid (recommended)",
    helper: "Combines meaning-based and keyword search for the best overall results.",
  },
  {
    value: "dense",
    label: "Dense (meaning-based)",
    helper: "Finds passages by meaning, even when the exact words differ.",
  },
  {
    value: "sparse",
    label: "Sparse (keyword / BM25)",
    helper: "Finds passages by exact keyword match -- best for names, codes, and jargon.",
  },
];

/** Returns an error message when `raw` is not an acceptable value, else null. */
function validateNumeric(field: NumericFieldKey, raw: string): string | null {
  const { min, max, label } = NUMERIC_BOUNDS[field];
  if (raw.trim() === "") return `Enter a number (${label}).`;
  const value = Number(raw);
  if (!Number.isFinite(value)) return `Enter a number (${label}).`;
  if (value < min || value > max) return `Must be between ${label}.`;
  if (field !== "temperature" && !Number.isInteger(value)) return "Must be a whole number.";
  return null;
}

/** Tiny inline per-field save indicator -- deliberately not a badge and not
 * plain color, so it reads as a distinct signal from both the API-key
 * StatusBadge (persistent state) and the Test Connection result (action
 * outcome). Icon-only + aria-hidden; the actual announcement goes through
 * the shared live region below so screen readers hear it once, not twice.
 *
 * "Saved" is spelled out rather than left as a bare checkmark: saving happens
 * on blur, which is the same instant the user's attention moves elsewhere, so
 * a 3.5px glyph in the field they just left was easy to miss entirely. */
function FieldStatusIcon({ status }: { status?: FieldSaveStatus }) {
  if (status === "saving") {
    return (
      <Loader2Icon
        className="size-3.5 shrink-0 animate-spin text-muted-foreground"
        aria-hidden="true"
      />
    );
  }
  if (status === "success") {
    return (
      <span
        className="flex shrink-0 items-center gap-1 text-[11px] font-medium text-success"
        aria-hidden="true"
      >
        <CheckIcon className="size-3.5 shrink-0" />
        Saved
      </span>
    );
  }
  if (status === "error") {
    return <CircleAlertIcon className="size-3.5 shrink-0 text-destructive" aria-hidden="true" />;
  }
  return null;
}

function Field({
  label,
  htmlFor,
  helper,
  status,
  error,
  children,
}: {
  label: string;
  htmlFor?: string;
  /** Explanatory text -- no longer rendered inline. A field with `helper`
   * gets an info icon next to its label, invisible until the label itself
   * is hovered or focused (a plain default cursor, not `cursor-help` --
   * the icon alone is the "there's more here" affordance, a question-mark
   * cursor on top of it was redundant). Hovering or focusing it opens the
   * tooltip immediately -- no `delayDuration` override, inheriting the app-
   * wide `TooltipProvider`'s own 0ms default (Providers.tsx); this used to
   * be a deliberate 1000ms so the tooltip couldn't feel more urgent than a
   * saved-field toast, but a further delay wasn't worth the read-on-demand
   * text now behind an already-hidden-until-hover icon. This page had
   * accumulated a permanent paragraph
   * of guidance under nearly every field -- correct, but it made the form
   * read as a wall of text before anyone had asked a single question.
   * Progressive disclosure (docs/DESIGN_PRINCIPLES.md, "Structure"): the
   * common case is filling in the field, not reading an explanation of it. */
  helper?: string;
  status?: FieldSaveStatus;
  /** Client-side validation message. Always shown directly, never behind a
   * hover -- unlike `helper`, this is something the user must act on right
   * now, and the value is never sent while it's set. */
  error?: string;
  children: ReactNode;
}) {
  const labelElement = helper ? (
    <Tooltip>
      <TooltipTrigger asChild>
        <Label htmlFor={htmlFor} className="group w-fit pt-1.5 text-xs text-muted-foreground">
          {label}
          <InfoIcon
            className="size-3 shrink-0 opacity-0 transition-opacity duration-fast ease-standard group-hover:opacity-60 group-focus-within:opacity-60"
            aria-hidden="true"
          />
        </Label>
      </TooltipTrigger>
      <TooltipContent side="right" className="max-w-64 text-left text-[11px] leading-snug">
        {helper}
      </TooltipContent>
    </Tooltip>
  ) : (
    <Label htmlFor={htmlFor} className="pt-1.5 text-xs text-muted-foreground">
      {label}
    </Label>
  );

  return (
    <div className="grid grid-cols-[140px_1fr] items-start gap-3">
      {labelElement}
      <div className="flex flex-col gap-1">
        <div className="flex items-center gap-1.5">
          {children}
          {!error && <FieldStatusIcon status={status} />}
        </div>
        {error && (
          <p className="text-[11px] leading-snug font-medium text-destructive">{error}</p>
        )}
      </div>
    </div>
  );
}

/**
 * Settings for both modes, one page, laid out as a two-column card grid on a
 * wide window (see the layout comment at the grid itself):
 *   - General (theme): mode-agnostic, works offline, no backend needed.
 *   - Connections (More data sources): cloud mode only (sign-in, Drive
 *     folder). Named for what it offers rather than for the backend it
 *     happens to use -- "Cloud / Connections" described the implementation.
 *   - Omni balance: both modes (cloud: only once signed in) -- GET/POST
 *     /license/* on whichever backend is active, byte-identical wire shape
 *     via api_shared/wire.py's LicenseStatusOut, same reasoning as LLM below.
 *   - LLM + Advanced (provider/model/temperature/tokens/default results):
 *     both modes now -- apps/api_cloud gained its own /settings route
 *     (tenant-scoped instead of desktop's one process-wide config), sharing
 *     the exact wire shape via api_shared/wire.py, so real-settings.ts works
 *     unmodified in either mode. Titled "LLM", not "AI": Image Analysis
 *     (VLM) and Embedding are equally "AI", so the old title named the
 *     category rather than this card's actual subject.
 *     See docs/SETTINGS_ARCHITECTURE.md.
 * Originally ported from feature/omnifile-v1-ui as desktop-only (General/LLM/
 * Advanced sections existed there, never on this branch) and merged with
 * this branch's Connections section; the LLM/Advanced desktop-only
 * gate was removed once cloud's own /settings route existed to answer it.
 *
 * Grounded the same way Library is: GenerationConfig and
 * RetrievalConfig.default_top_k are the only values cheap to change live
 * (no embedding-model reload) -- POST /settings actually rebuilds the
 * running AnswerService in both modes (confirmed on the source branch: a
 * lowered max-tokens visibly truncated a real Ask answer). Embedding model,
 * language, and a Developer tier are all deliberately absent: none are
 * backed by anything real today.
 */
export function SettingsPage() {
  const cloudModeEnabled = useBackendModeStore((s) => s.cloudModeEnabled);
  const health = useBackendHealth();
  const backendDown = !health.isLoading && !health.data?.reachable;
  const { theme, setTheme } = useTheme();
  const { account } = useCloudAccount();
  const typography = useUIStore((s) => s.typography);
  const setTypography = useUIStore((s) => s.setTypography);

  // Desktop always has "current config" (one process-wide AnswerService);
  // cloud only does once a tenant exists, i.e. once someone's signed in --
  // GET /settings on apps/api_cloud is 401 before that, same as every other
  // tenant-scoped cloud route.
  const settingsAvailable = !cloudModeEnabled || account !== null;

  const { data, isLoading, refetch } = useQuery({
    queryKey: ["settings", cloudModeEnabled],
    queryFn: getSettings,
    enabled: !backendDown && settingsAvailable,
  });

  // Shared across the LLM/VLM/Embedding Model fields' ModelCombobox `options`
  // below -- same queryKey OllamaModelPicker uses, so this doesn't add a
  // second fetch, just a second reader of the same cached result. Desktop-
  // only: cloud has no local machine to run Ollama on (see real-ollama.ts).
  const ollamaModelsQuery = useQuery({
    queryKey: ["ollama-models"],
    queryFn: listOllamaModels,
    enabled: !backendDown && !cloudModeEnabled,
  });
  const ollamaInstalledModelNames = ollamaModelsQuery.data?.models.map((m) => m.name) ?? [];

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

  // Embedding is desktop-only (see real-settings.ts docstring): cloud has no
  // /settings/embedding route at all, so this query never fires in cloud mode.
  const embeddingQuery = useQuery({
    queryKey: ["embedding-settings"],
    queryFn: getEmbeddingSettings,
    enabled: !backendDown && !cloudModeEnabled,
  });
  const [embeddingDraft, setEmbeddingDraft] = useState<EmbeddingSettings | null>(null);
  const [lastSeenEmbedding, setLastSeenEmbedding] = useState<
    EmbeddingSettings | null | undefined
  >(undefined);
  if (embeddingQuery.data !== lastSeenEmbedding) {
    setLastSeenEmbedding(embeddingQuery.data);
    if (embeddingQuery.data) setEmbeddingDraft(embeddingQuery.data);
  }
  const [embeddingSaving, setEmbeddingSaving] = useState(false);
  const [embeddingError, setEmbeddingError] = useState<string | null>(null);
  const embeddingDirty =
    !!embeddingDraft &&
    !!embeddingQuery.data &&
    (embeddingDraft.provider !== embeddingQuery.data.provider ||
      embeddingDraft.model !== embeddingQuery.data.model);
  const embeddingLocked = (embeddingQuery.data?.indexedFileCount ?? 0) > 0;

  async function saveEmbedding() {
    if (!embeddingDraft) return;
    setEmbeddingSaving(true);
    setEmbeddingError(null);
    try {
      const saved = await updateEmbeddingSettings({
        provider: embeddingDraft.provider,
        model: embeddingDraft.model,
      });
      setEmbeddingDraft(saved);
      await embeddingQuery.refetch();
      toast.success("Embedding model updated.");
    } catch (err) {
      const message = err instanceof Error ? err.message : "Couldn't save.";
      setEmbeddingError(message);
      toast.error("Couldn't save embedding settings", { description: message });
    } finally {
      setEmbeddingSaving(false);
    }
  }

  function switchEmbeddingProvider(provider: EmbeddingProvider) {
    if (!embeddingDraft) return;
    setEmbeddingDraft({
      ...embeddingDraft,
      provider,
      model:
        provider === "ollama" ? OLLAMA_DEFAULT_EMBEDDING_MODEL : "sentence-transformers/all-MiniLM-L6-v2",
    });
  }

  const [fieldStatus, setFieldStatus] = useState<Partial<Record<FieldKey, FieldSaveStatus>>>({});
  const [fieldErrors, setFieldErrors] = useState<Partial<Record<NumericFieldKey, string>>>({});
  const [liveMessage, setLiveMessage] = useState("");
  const [testResult, setTestResult] = useState<{ success: boolean; message: string } | null>(null);
  const [testing, setTesting] = useState(false);
  const [vlmTestResult, setVlmTestResult] = useState<{ success: boolean; message: string } | null>(
    null
  );
  const [vlmTesting, setVlmTesting] = useState(false);

  // Switching provider resets model/baseUrl server-side, so editing those
  // fields (or re-submitting a provider change) mid-flight could race the
  // in-flight request -- the AI section's provider-dependent controls stay
  // disabled until this settles.
  const switchingProvider = fieldStatus.provider === "saving";
  const switchingVlmProvider = fieldStatus.vlmProvider === "saving";

  /** Blur handler for the numeric fields: validate first, and only save when
   * the value is actually acceptable. Previously any typed value went straight
   * to the backend on blur, so an out-of-range one was only rejected after a
   * round trip -- or silently accepted. */
  function saveNumeric(
    field: NumericFieldKey,
    raw: string,
    toPartial: (n: number) => Partial<Settings>
  ) {
    const error = validateNumeric(field, raw);
    setFieldErrors((s) => ({ ...s, [field]: error ?? undefined }));
    if (error) {
      setLiveMessage(`${FIELD_LABELS[field]}: ${error}`);
      return;
    }
    void save(field, toPartial(Number(raw)));
  }

  async function save(field: FieldKey, partial: Partial<Settings>) {
    if (!draft) return;
    const next = { ...draft, ...partial };
    setDraft(next);
    setFieldStatus((s) => ({ ...s, [field]: "saving" }));
    try {
      const saved = await updateSettings(partial);
      setDraft(saved);
      setTestResult(null);
      setFieldStatus((s) => ({ ...s, [field]: "success" }));
      setLiveMessage(`${FIELD_LABELS[field]} saved.`);
      window.setTimeout(() => {
        setFieldStatus((s) => (s[field] === "success" ? { ...s, [field]: undefined } : s));
      }, 2000);
    } catch (err) {
      setFieldStatus((s) => ({ ...s, [field]: "error" }));
      setLiveMessage(`Couldn't save ${FIELD_LABELS[field]}.`);
      toast.error("Couldn't save settings", {
        description: err instanceof Error ? err.message : String(err),
      });
      void refetch();
    }
  }

  function switchProvider(provider: Provider) {
    void save(
      "provider",
      provider === "ollama"
        ? { provider, model: OLLAMA_DEFAULT_MODEL, baseUrl: OLLAMA_DEFAULT_BASE_URL }
        : { provider, model: GROQ_MODEL_PRESETS[0], baseUrl: "https://api.groq.com/openai/v1" }
    );
  }

  function switchVlmProvider(provider: Provider) {
    void save(
      "vlmProvider",
      provider === "ollama"
        ? { vlmProvider: provider, vlmModel: OLLAMA_DEFAULT_VLM_MODEL, vlmBaseUrl: OLLAMA_DEFAULT_BASE_URL }
        : {
            vlmProvider: provider,
            vlmModel: GROQ_VLM_MODEL_PRESETS[0],
            vlmBaseUrl: "https://api.groq.com/openai/v1",
          }
    );
  }

  async function runTestConnection() {
    setTesting(true);
    setTestResult(null);
    try {
      const result = await testConnection("llm");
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

  async function runVlmTestConnection() {
    setVlmTesting(true);
    setVlmTestResult(null);
    try {
      const result = await testConnection("vlm");
      setVlmTestResult(result);
    } catch (err) {
      setVlmTestResult({
        success: false,
        message: err instanceof Error ? err.message : "Test failed.",
      });
    } finally {
      setVlmTesting(false);
    }
  }

  return (
    <div className="flex h-full flex-col">
      <div className="bg-background border-b border-border/60 px-6 py-3">
        <h1 className="text-sm font-medium text-foreground">Settings</h1>
      </div>

      {/* One shared live region for every per-field save outcome -- announced
          once, not per-field, so rapid edits across fields don't queue up a
          screen reader announcement backlog. */}
      <div role="status" aria-live="polite" className="sr-only">
        {liveMessage}
      </div>

      <div className="flex flex-1 flex-col overflow-y-auto p-6">
        {/* Two columns on a wide window rather than one narrow stack: these
            are short forms, and a single max-w-lg column left most of the
            page empty. items-start so a short card (Connections) keeps its
            natural height instead of stretching to match a tall neighbour
            (Embedding). The pairs -- General/Omni balance, LLM/Image
            analysis, Embedding/Connections -- are DOM order, not placement
            classes, so a card that drops out in cloud mode or on a narrow
            window simply reflows instead of leaving a hole. The container
            is capped at max-w-lg below `xl` so the one-column fallback
            keeps the width these cards were designed at -- carrying
            max-w-6xl down into it would stretch a single card to ~1000px
            and strand each field's control far from its label.

            General and Omni balance are the one pair that opts back into
            `self-stretch` (on both, so whichever is naturally taller still
            defines the row -- not a one-way "General grows" rule that would
            silently break if Omni balance's own content ever shrank).
            General's three short rows (Theme/Interface scale/Typography)
            read as noticeably shorter than Omni balance's balance display
            + Redeem row sitting right next to it; LLM/Image analysis and
            Embedding/Connections don't get the same treatment on purpose --
            those pairs are a genuinely long form next to a short one, where
            stretching the short card would just add dead space, which is
            exactly the case items-start was chosen for above. */}
        <div className="mx-auto grid w-full max-w-lg grid-cols-1 items-start gap-6 xl:max-w-6xl xl:grid-cols-2">
          <Card className="w-full self-stretch">
            <CardHeader>
              <h2 className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">
                General
              </h2>
            </CardHeader>
            <CardContent>
              {/* Breathing room between fields -- CardContent has no gap of
                  its own, so without this wrapper the rows sat flush against
                  each other. */}
              <div className="flex flex-col gap-4">
                <Field label="Theme" htmlFor="theme-select">
                  <Select value={theme} onValueChange={setTheme}>
                    <SelectTrigger id="theme-select" className="w-40">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value="light">Light</SelectItem>
                      <SelectItem value="dark">Dark</SelectItem>
                      <SelectItem value="system">System</SelectItem>
                    </SelectContent>
                  </Select>
                </Field>
                <Field label="Interface scale" htmlFor="zoom-control">
                  <div id="zoom-control">
                    <ZoomControl />
                  </div>
                </Field>
                <Field label="Typography" htmlFor="typography-switch">
                  <div className="flex items-center gap-2.5">
                    <span
                      className={cn(
                        "text-xs",
                        typography === "sans"
                          ? "font-medium text-foreground"
                          : "text-muted-foreground"
                      )}
                    >
                      Sans Serif
                    </span>
                    <Switch
                      id="typography-switch"
                      checked={typography === "serif"}
                      onCheckedChange={(checked) => setTypography(checked ? "serif" : "sans")}
                      aria-label="Toggle serif typography"
                    />
                    <span
                      className={cn(
                        "font-serif text-xs",
                        typography === "serif"
                          ? "font-medium text-foreground"
                          : "text-muted-foreground"
                      )}
                    >
                      Serif
                    </span>
                  </div>
                </Field>
              </div>
            </CardContent>
          </Card>

          {!backendDown && settingsAvailable && (
            <Card className="w-full self-stretch">
              <CardHeader>
                <h2 className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">
                  Omni balance
                </h2>
              </CardHeader>
              <CardContent>
                <OmniBalanceCard />
              </CardContent>
            </Card>
          )}

          {!backendDown && settingsAvailable && (
            <Card className="w-full">
              <CardHeader>
                <h2 className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">
                  Text (LLM)
                </h2>
              </CardHeader>
              <CardContent>
                {isLoading || !draft ? (
                  <p className="text-sm text-muted-foreground">Loading current configuration…</p>
                ) : (
                  <div className="flex flex-col gap-3">
                    <Field
                      label="Provider"
                      htmlFor="provider-select"
                      status={fieldStatus.provider}
                      // Stated at the point of choice, not buried in a docs page:
                      // this is the one setting that decides whether document
                      // content leaves the machine. Both claims are enforced --
                      // config/ai_provider.py resolves Ask, image analysis and
                      // Organization together and refuses a hosted endpoint in
                      // local mode.
                      helper={
                        draft.provider === "ollama"
                          ? "Run all LLM calls locally."
                          : "Sends document text and images to Groq for answering, image analysis and Organization."
                      }
                    >
                      <Select
                        value={draft.provider}
                        onValueChange={switchProvider}
                        disabled={switchingProvider}
                      >
                        <SelectTrigger id="provider-select" className="w-40">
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
                          {draft.apiKeyPresent ? "GROQ_API_KEYS loaded" : "GROQ_API_KEYS missing"}
                        </StatusBadge>
                      </Field>
                    )}

                    {/* Test-mode only, twice over: this whole block is compiled
                        out unless VITE_ENABLE_INJECTION_DEMO=1, and the backend
                        additionally reports injectionDemoAvailable=false (and
                        ignores the change) unless it was started with
                        OMNIFILE_ENABLE_INJECTION_DEMO=1. Rendered only when both
                        agree, so a demo frontend pointed at a normal backend
                        shows no control it cannot actually operate. */}
                    {INJECTION_DEMO_ENABLED && draft.injectionDemoAvailable && (
                      <Field
                        label={FIELD_LABELS.promptHardening}
                        htmlFor="prompt-hardening-toggle"
                        status={fieldStatus.promptHardening}
                        helper={
                          draft.promptHardening
                            ? "Retrieved passages are treated as untrusted data."
                            : "Demo only — documents can steer answers until this is back on."
                        }
                      >
                        <div className="flex items-center gap-2">
                          <input
                            id="prompt-hardening-toggle"
                            type="checkbox"
                            checked={draft.promptHardening}
                            onChange={(e) =>
                              void save("promptHardening", { promptHardening: e.target.checked })
                            }
                            className="size-4 accent-primary"
                          />
                          <StatusBadge tone={draft.promptHardening ? "success" : "danger"}>
                            {draft.promptHardening ? "Protected" : "Vulnerable"}
                          </StatusBadge>
                        </div>
                      </Field>
                    )}

                    {draft.provider === "ollama" && (
                      <Field label="Base URL" htmlFor="base-url-input" status={fieldStatus.baseUrl}>
                        <Input
                          id="base-url-input"
                          key={draft.baseUrl}
                          defaultValue={draft.baseUrl}
                          onBlur={(e) => void save("baseUrl", { baseUrl: e.target.value })}
                          disabled={switchingProvider}
                          className="h-8 text-sm"
                        />
                      </Field>
                    )}

                    <Field label="Model" htmlFor="model-input" status={fieldStatus.model}>
                      <ModelCombobox
                        id="model-input"
                        key={`${draft.provider}:${draft.model}`}
                        value={draft.model}
                        options={draft.provider === "groq" ? GROQ_MODEL_PRESETS : ollamaInstalledModelNames}
                        // Groq's catalog is closed and short enough to list
                        // in full -- a value outside it is always wrong
                        // (this is exactly how llama-3.3-70b-versatile kept
                        // getting saved after Groq retired it). Ollama has
                        // no fixed catalog; see ModelCombobox's own docstring.
                        strict={draft.provider === "groq"}
                        onCommit={(model) => void save("model", { model })}
                        disabled={switchingProvider}
                      />
                    </Field>

                    {draft.provider === "ollama" && (
                      <div className="flex flex-col gap-2 pl-[152px]">
                        <OllamaModelPicker modelRole="llm" model={draft.model} />
                        <MachineRecommendations
                          modelRole="llm"
                          onPick={(model) => void save("model", { model })}
                        />
                      </div>
                    )}

                    <Field
                      label="Temperature"
                      htmlFor="temperature-input"
                      status={fieldStatus.temperature}
                      error={fieldErrors.temperature}
                      helper="Lower is more focused, higher is more varied."
                    >
                      <Input
                        id="temperature-input"
                        type="number"
                        min={NUMERIC_BOUNDS.temperature.min}
                        max={NUMERIC_BOUNDS.temperature.max}
                        step={0.1}
                        defaultValue={draft.temperature}
                        onBlur={(e) =>
                          saveNumeric("temperature", e.target.value, (n) => ({ temperature: n }))
                        }
                        disabled={switchingProvider}
                        className="h-8 w-24 text-sm"
                      />
                    </Field>

                    <div className="mt-1 flex items-center gap-3">
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => void runTestConnection()}
                        disabled={testing || switchingProvider}
                      >
                        {testing ? "Testing…" : "Test connection"}
                      </Button>
                      {testResult && (
                        <span
                          role="status"
                          aria-live="polite"
                          className={cn(
                            "flex items-center gap-1.5 text-xs",
                            testResult.success ? "text-success" : "text-destructive"
                          )}
                        >
                          {testResult.success ? (
                            <CheckCircle2Icon className="size-3.5 shrink-0" aria-hidden="true" />
                          ) : (
                            <XCircleIcon className="size-3.5 shrink-0" aria-hidden="true" />
                          )}
                          {testResult.message}
                        </span>
                      )}
                    </div>
                  </div>
                )}
              </CardContent>
            </Card>
          )}

          {!backendDown && settingsAvailable && (
            <Card className="w-full">
              <CardHeader>
                <h2 className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">
                  Images (VLM)
                </h2>
              </CardHeader>
              <CardContent>
                {isLoading || !draft ? (
                  <p className="text-sm text-muted-foreground">Loading current configuration…</p>
                ) : (
                  <div className="flex flex-col gap-3">
                    <Field
                      label="Provider"
                      htmlFor="vlm-provider-select"
                      status={fieldStatus.vlmProvider}
                    >
                      <Select
                        value={draft.vlmProvider}
                        onValueChange={switchVlmProvider}
                        disabled={switchingVlmProvider}
                      >
                        <SelectTrigger id="vlm-provider-select" className="w-40">
                          <SelectValue />
                        </SelectTrigger>
                        <SelectContent>
                          <SelectItem value="groq">Groq (cloud)</SelectItem>
                          <SelectItem value="ollama">Ollama (local)</SelectItem>
                        </SelectContent>
                      </Select>
                    </Field>

                    {draft.vlmProvider === "groq" && (
                      <Field label="API key">
                        <StatusBadge tone={draft.vlmApiKeyPresent ? "success" : "danger"}>
                          {draft.vlmApiKeyPresent ? "GROQ_API_KEY loaded" : "GROQ_API_KEY missing"}
                        </StatusBadge>
                      </Field>
                    )}

                    {draft.vlmProvider === "ollama" && (
                      <Field
                        label="Base URL"
                        htmlFor="vlm-base-url-input"
                        status={fieldStatus.vlmBaseUrl}
                      >
                        <Input
                          id="vlm-base-url-input"
                          key={draft.vlmBaseUrl}
                          defaultValue={draft.vlmBaseUrl}
                          onBlur={(e) => void save("vlmBaseUrl", { vlmBaseUrl: e.target.value })}
                          disabled={switchingVlmProvider}
                          className="h-8 text-sm"
                        />
                      </Field>
                    )}

                    <Field
                      label="Model"
                      htmlFor="vlm-model-input"
                      status={fieldStatus.vlmModel}
                    >
                      <ModelCombobox
                        id="vlm-model-input"
                        key={`${draft.vlmProvider}:${draft.vlmModel}`}
                        value={draft.vlmModel}
                        options={
                          draft.vlmProvider === "groq" ? GROQ_VLM_MODEL_PRESETS : ollamaInstalledModelNames
                        }
                        strict={draft.vlmProvider === "groq"}
                        onCommit={(model) => void save("vlmModel", { vlmModel: model })}
                        disabled={switchingVlmProvider}
                      />
                    </Field>

                    {draft.vlmProvider === "ollama" && (
                      <div className="flex flex-col gap-2 pl-[152px]">
                        <OllamaModelPicker modelRole="vlm" model={draft.vlmModel} />
                        <MachineRecommendations
                          modelRole="vlm"
                          onPick={(model) => void save("vlmModel", { vlmModel: model })}
                        />
                      </div>
                    )}

                    <div className="mt-1 flex items-center gap-3">
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => void runVlmTestConnection()}
                        disabled={vlmTesting || switchingVlmProvider}
                      >
                        {vlmTesting ? "Testing…" : "Test connection"}
                      </Button>
                      {vlmTestResult && (
                        <span
                          role="status"
                          aria-live="polite"
                          className={cn(
                            "flex items-center gap-1.5 text-xs",
                            vlmTestResult.success ? "text-success" : "text-destructive"
                          )}
                        >
                          {vlmTestResult.success ? (
                            <CheckCircle2Icon className="size-3.5 shrink-0" aria-hidden="true" />
                          ) : (
                            <XCircleIcon className="size-3.5 shrink-0" aria-hidden="true" />
                          )}
                          {vlmTestResult.message}
                        </span>
                      )}
                    </div>
                  </div>
                )}
              </CardContent>
            </Card>
          )}

          {!backendDown && !cloudModeEnabled && (
            <Card className="w-full">
              <CardHeader>
                <h2 className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">
                  Embedding
                </h2>
              </CardHeader>
              <CardContent>
                {embeddingQuery.isLoading || !embeddingDraft ? (
                  <p className="text-sm text-muted-foreground">Loading current configuration…</p>
                ) : (
                  <div className="flex flex-col gap-3">
                    {embeddingLocked && (
                      <ErrorState
                        className="text-left"
                        title="Index isn't empty"
                        description={`${embeddingDraft.indexedFileCount} file(s) are currently indexed. Changing the embedding model invalidates every existing vector -- remove all indexed folders first, then change this.`}
                      />
                    )}

                    <Field label="Provider" htmlFor="embedding-provider-select">
                      <Select
                        value={embeddingDraft.provider}
                        onValueChange={switchEmbeddingProvider}
                        disabled={embeddingLocked || embeddingSaving}
                      >
                        <SelectTrigger id="embedding-provider-select" className="w-40">
                          <SelectValue />
                        </SelectTrigger>
                        <SelectContent>
                          <SelectItem value="local">Local (sentence-transformers)</SelectItem>
                          <SelectItem value="ollama">Ollama (local)</SelectItem>
                        </SelectContent>
                      </Select>
                    </Field>

                    <Field
                      label="Model"
                      htmlFor="embedding-model-input"
                      error={embeddingError ?? undefined}
                    >
                      <ModelCombobox
                        id="embedding-model-input"
                        key={`${embeddingDraft.provider}:${embeddingDraft.model}`}
                        value={embeddingDraft.model}
                        options={
                          embeddingDraft.provider === "ollama" ? ollamaInstalledModelNames : []
                        }
                        // Neither embedding provider has a closed catalog
                        // the way Groq's LLM/VLM presets do -- "local" has
                        // no list here at all (falls back to a plain typed
                        // field, options=[]), and Ollama's is open by
                        // design like the fields above.
                        strict={false}
                        onCommit={(model) => setEmbeddingDraft({ ...embeddingDraft, model })}
                        disabled={embeddingLocked || embeddingSaving}
                      />
                    </Field>

                    {embeddingDraft.provider === "ollama" && (
                      <div className="flex flex-col gap-2 pl-[152px]">
                        <OllamaModelPicker modelRole="embedding" model={embeddingDraft.model} />
                        <MachineRecommendations
                          modelRole="embedding"
                          onPick={(model) => setEmbeddingDraft({ ...embeddingDraft, model })}
                        />
                      </div>
                    )}

                    {embeddingDraft.provider === "local" && (
                      <div className="flex flex-col gap-2 pl-[152px]">
                        <LocalModelPicker model={embeddingDraft.model} />
                      </div>
                    )}

                    <div className="mt-1">
                      <Button
                        size="sm"
                        onClick={() => void saveEmbedding()}
                        disabled={embeddingLocked || embeddingSaving || !embeddingDirty}
                      >
                        {embeddingSaving ? "Saving…" : "Save"}
                      </Button>
                    </div>
                  </div>
                )}
              </CardContent>
            </Card>
          )}

          <Card className="w-full">
            <CardHeader>
              <h2 className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">
                Connections (More data sources)
              </h2>
            </CardHeader>
            <CardContent className="flex flex-col gap-3">
              <CloudModeToggle />
              {cloudModeEnabled && (
                <>
                  <AccountStatus />
                  <DriveConnectionCard />
                </>
              )}
            </CardContent>
          </Card>

          {backendDown && (
            <div className="flex justify-center xl:col-span-2">
              <ErrorState
                className="max-w-md"
                title="Backend unavailable"
                description="AI and retrieval settings need the backend -- appearance and Connections above still work offline."
              />
            </div>
          )}

          {!backendDown && settingsAvailable && draft && (
            <Card className="w-full xl:col-span-2">
              <CardContent className="pt-5">
                <Disclosure>
                  <DisclosureTrigger className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">
                    Advanced
                  </DisclosureTrigger>
                  <DisclosureContent>
                    <div className="mt-3 flex flex-col gap-3">
                      <Field
                        label="Max answer tokens"
                        htmlFor="max-tokens-input"
                        status={fieldStatus.maxTokens}
                        error={fieldErrors.maxTokens}
                        helper="Longest answer the model may produce."
                      >
                        <Input
                          id="max-tokens-input"
                          type="number"
                          min={NUMERIC_BOUNDS.maxTokens.min}
                          max={NUMERIC_BOUNDS.maxTokens.max}
                          defaultValue={draft.maxTokens}
                          onBlur={(e) =>
                            saveNumeric("maxTokens", e.target.value, (n) => ({ maxTokens: n }))
                          }
                          className="h-8 w-28 text-sm"
                        />
                      </Field>
                      <Field
                        label="Context budget"
                        htmlFor="context-tokens-input"
                        status={fieldStatus.contextTokens}
                        error={fieldErrors.contextTokens}
                        helper="Retrieved context sent to the model per answer. Keep it below your model’s context window."
                      >
                        <Input
                          id="context-tokens-input"
                          type="number"
                          min={NUMERIC_BOUNDS.contextTokens.min}
                          max={NUMERIC_BOUNDS.contextTokens.max}
                          defaultValue={draft.contextTokens}
                          onBlur={(e) =>
                            saveNumeric("contextTokens", e.target.value, (n) => ({
                              contextTokens: n,
                            }))
                          }
                          className="h-8 w-28 text-sm"
                        />
                      </Field>
                      <Field
                        label="Default results"
                        htmlFor="default-top-k-input"
                        status={fieldStatus.defaultTopK}
                        error={fieldErrors.defaultTopK}
                        helper="Results returned when a search doesn’t specify a count."
                      >
                        <Input
                          id="default-top-k-input"
                          type="number"
                          min={NUMERIC_BOUNDS.defaultTopK.min}
                          max={NUMERIC_BOUNDS.defaultTopK.max}
                          defaultValue={draft.defaultTopK}
                          onBlur={(e) =>
                            saveNumeric("defaultTopK", e.target.value, (n) => ({ defaultTopK: n }))
                          }
                          className="h-8 w-28 text-sm"
                        />
                      </Field>
                      <Field
                        label={FIELD_LABELS.searchMode}
                        htmlFor="search-mode-select"
                        status={fieldStatus.searchMode}
                        helper={
                          SEARCH_MODE_OPTIONS.find((o) => o.value === draft.searchMode)?.helper
                        }
                      >
                        <Select
                          value={draft.searchMode}
                          onValueChange={(value) =>
                            void save("searchMode", { searchMode: value as SearchMode })
                          }
                        >
                          <SelectTrigger id="search-mode-select" className="w-56">
                            <SelectValue />
                          </SelectTrigger>
                          <SelectContent>
                            {SEARCH_MODE_OPTIONS.map((o) => (
                              <SelectItem key={o.value} value={o.value}>
                                {o.label}
                              </SelectItem>
                            ))}
                          </SelectContent>
                        </Select>
                      </Field>
                      <Field
                        label={FIELD_LABELS.rerankingEnabled}
                        htmlFor="reranking-switch"
                        status={fieldStatus.rerankingEnabled}
                        helper="Re-scores results for relevance after retrieval, at the cost of a little latency. Saving this rebuilds the search index in memory, so it takes a moment longer than other settings."
                      >
                        <div className="flex items-center gap-2.5">
                          <Switch
                            id="reranking-switch"
                            checked={draft.rerankingEnabled}
                            onCheckedChange={(checked) =>
                              void save("rerankingEnabled", { rerankingEnabled: checked })
                            }
                          />
                          <span className="text-xs text-muted-foreground">
                            {draft.rerankingEnabled ? "On" : "Off"}
                          </span>
                        </div>
                      </Field>
                    </div>
                  </DisclosureContent>
                </Disclosure>
              </CardContent>
            </Card>
          )}
        </div>
      </div>
    </div>
  );
}
