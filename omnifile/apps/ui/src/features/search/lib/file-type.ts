import {
  FileIcon,
  FileImageIcon,
  FileSpreadsheetIcon,
  FileTextIcon,
  PresentationIcon,
  type LucideIcon,
} from "lucide-react";

/** Search's file-type filter categories -- one checkbox per category, each
 * expanding to one or more raw extensions before a request is built. Order
 * here is also the UI's display order. */
export type FileTypeCategory =
  | "pdf" | "word" | "powerpoint" | "spreadsheet" | "text" | "image"
  // Not backed by any TYPES entry / extensions -- indexing doesn't support
  // audio/video yet. Exists only so the filter UI has a real category to
  // show (disabled) rather than reusing an unrelated one.
  | "audio-video";

export interface FileTypeMeta {
  /** Short badge text, e.g. "PDF", "DOCX". */
  label: string;
  icon: LucideIcon;
  /** Tailwind classes for the badge's icon + background -- a fixed
   * per-type identity color (red=PDF, blue=Word, orange=PowerPoint,
   * green=spreadsheet/CSV, purple=image, slate=plain text), the same
   * convention Office/Explorer file icons use. Deliberately not the app's
   * semantic tokens (success/warning/danger) -- file-type color is a
   * content-identity signal, not a status. */
  badgeClassName: string;
  category: FileTypeCategory;
}

const IMAGE_EXTENSIONS = new Set(["png", "jpg", "jpeg", "gif", "bmp", "webp", "tiff"]);

const TYPES: Record<string, FileTypeMeta> = {
  pdf: { label: "PDF", icon: FileTextIcon, badgeClassName: "bg-red-500 text-white", category: "pdf" },
  docx: { label: "DOCX", icon: FileTextIcon, badgeClassName: "bg-blue-500 text-white", category: "word" },
  doc: { label: "DOC", icon: FileTextIcon, badgeClassName: "bg-blue-500 text-white", category: "word" },
  pptx: { label: "PPTX", icon: PresentationIcon, badgeClassName: "bg-orange-500 text-white", category: "powerpoint" },
  ppt: { label: "PPT", icon: PresentationIcon, badgeClassName: "bg-orange-500 text-white", category: "powerpoint" },
  csv: { label: "CSV", icon: FileSpreadsheetIcon, badgeClassName: "bg-green-600 text-white", category: "spreadsheet" },
  txt: { label: "TXT", icon: FileTextIcon, badgeClassName: "bg-slate-500 text-white", category: "text" },
  md: { label: "MD", icon: FileTextIcon, badgeClassName: "bg-slate-500 text-white", category: "text" },
};

for (const ext of IMAGE_EXTENSIONS) {
  TYPES[ext] = {
    label: ext.toUpperCase(),
    icon: FileImageIcon,
    badgeClassName: "bg-purple-500 text-white",
    category: "image",
  };
}

/** category -> its extensions, built once from TYPES so the filter UI and
 * the API-request-building code both derive from the single taxonomy above
 * rather than a second, hand-maintained list. */
export const CATEGORY_EXTENSIONS: Record<FileTypeCategory, string[]> = (() => {
  const byCategory: Record<string, string[]> = {};
  for (const [ext, meta] of Object.entries(TYPES)) {
    (byCategory[meta.category] ??= []).push(ext);
  }
  return byCategory as Record<FileTypeCategory, string[]>;
})();

export function extensionsForCategory(category: FileTypeCategory): string[] {
  return CATEGORY_EXTENSIONS[category] ?? [];
}

// "audio-video" is deliberately never a key in CATEGORY_EXTENSIONS above
// (built from TYPES, which has no audio/video entries) -- extensionsForCategory
// falls back to [] for it via the `??` above, so it's always inert.

export interface FileTypeFilterOption {
  category: FileTypeCategory;
  label: string;
  disabled?: boolean;
  disabledReason?: string;
}

/** Static, ordered list the file-type filter UI renders -- one row per
 * category, plus Audio/Video shown last and disabled: not omitted, since a
 * user with audio/video in their library should see it's a known gap, not
 * wonder why the option is missing entirely. Not backed by any extensions;
 * indexing doesn't support these formats yet (see CLAUDE.md). */
export const FILE_TYPE_FILTER_OPTIONS: FileTypeFilterOption[] = [
  { category: "pdf", label: "PDF" },
  { category: "word", label: "Word" },
  { category: "powerpoint", label: "PowerPoint" },
  { category: "spreadsheet", label: "Spreadsheet" },
  { category: "text", label: "Text" },
  { category: "image", label: "Images" },
  {
    category: "audio-video",
    label: "Audio/Video",
    disabled: true,
    disabledReason: "Audio and video indexing isn't supported yet",
  },
];

export function extensionOf(path: string): string {
  const name = path.split(/[\\/]/).pop() ?? path;
  const ext = name.split(".").pop();
  return ext && ext !== name ? ext.toLowerCase() : "";
}

export function fileNameOf(path: string): string {
  return path.split(/[\\/]/).pop() ?? path;
}

export function isImagePath(path: string): boolean {
  return IMAGE_EXTENSIONS.has(extensionOf(path));
}

export function fileTypeOf(path: string): FileTypeMeta {
  const ext = extensionOf(path);
  return (
    TYPES[ext] ?? {
      label: ext ? ext.toUpperCase() : "DOC",
      icon: FileIcon,
      badgeClassName: "bg-muted-foreground text-white",
      category: "text",
    }
  );
}
