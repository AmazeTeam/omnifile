import { create } from "zustand";

import { apiClient } from "@/lib/api";

/** One file/folder the user attached to the chat being composed -- a chip
 * rendered above AskComposer. `jobIds` is what actually gets sent as
 * AskOptions.scopeJobIds; everything else is display-only. */
export interface Attachment {
  /** Client-generated, stable across the resolving -> resolved/error
   * transition -- lets the chip update in place instead of flashing. */
  id: string;
  path: string;
  name: string;
  isFolder: boolean;
  status: "resolving" | "resolved" | "error";
  jobIds: string[];
  docCount: number;
  errorMessage?: string;
}

interface AttachmentsState {
  attachments: Attachment[];
  /** Resolves each path against POST /ask/scope/resolve (see real-scope.ts)
   * and adds one chip per path, in flight state first so the chip appears
   * immediately rather than waiting on the round-trip. Paths already
   * attached (by path string) are skipped, not duplicated. */
  addPaths: (paths: string[]) => Promise<void>;
  remove: (id: string) => void;
  clear: () => void;
}

/**
 * Not keyed by chat id (unlike ask-store's turnsByChat): an attachment set
 * belongs to whatever the user is about to ask next, the same transient
 * scope AskPage's own `draft` question text already has -- see AskPage.tsx.
 * Zustand rather than component state only because the Browse button, the
 * drop zone, and the chip row all need to share it without prop drilling
 * through AskComposer's fairly flat prop list.
 */
export const useAttachmentsStore = create<AttachmentsState>((set, get) => ({
  attachments: [],

  addPaths: async (paths) => {
    const existingPaths = new Set(get().attachments.map((a) => a.path));
    const newPaths = paths.filter((p) => !existingPaths.has(p));
    if (newPaths.length === 0) return;

    const pending: Attachment[] = newPaths.map((path) => ({
      id: crypto.randomUUID(),
      path,
      name: path.split(/[\\/]/).filter(Boolean).pop() ?? path,
      isFolder: false,
      status: "resolving",
      jobIds: [],
      docCount: 0,
    }));
    set((s) => ({ attachments: [...s.attachments, ...pending] }));

    try {
      const items = await apiClient.resolveScope(newPaths);
      const byPath = new Map(items.map((item) => [item.path, item]));
      set((s) => ({
        attachments: s.attachments.map((a) => {
          const resolved = byPath.get(a.path);
          if (!resolved || !pending.some((p) => p.id === a.id)) return a;
          return {
            ...a,
            status: "resolved",
            name: resolved.name,
            isFolder: resolved.isFolder,
            jobIds: resolved.jobIds,
            docCount: resolved.docCount,
          };
        }),
      }));
    } catch (err) {
      const pendingIds = new Set(pending.map((p) => p.id));
      set((s) => ({
        attachments: s.attachments.map((a) =>
          pendingIds.has(a.id)
            ? {
                ...a,
                status: "error",
                errorMessage: err instanceof Error ? err.message : "Couldn't resolve this attachment.",
              }
            : a
        ),
      }));
    }
  },

  remove: (id) => set((s) => ({ attachments: s.attachments.filter((a) => a.id !== id) })),

  clear: () => set({ attachments: [] }),
}));
