import {
  FileIcon,
  FileImageIcon,
  FileSpreadsheetIcon,
  FileTextIcon,
  PresentationIcon,
  type LucideIcon,
} from "lucide-react";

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
}

const IMAGE_EXTENSIONS = new Set(["png", "jpg", "jpeg", "gif", "bmp", "webp", "tiff"]);

const TYPES: Record<string, FileTypeMeta> = {
  pdf: { label: "PDF", icon: FileTextIcon, badgeClassName: "bg-red-500 text-white" },
  docx: { label: "DOCX", icon: FileTextIcon, badgeClassName: "bg-blue-500 text-white" },
  doc: { label: "DOC", icon: FileTextIcon, badgeClassName: "bg-blue-500 text-white" },
  pptx: { label: "PPTX", icon: PresentationIcon, badgeClassName: "bg-orange-500 text-white" },
  ppt: { label: "PPT", icon: PresentationIcon, badgeClassName: "bg-orange-500 text-white" },
  csv: { label: "CSV", icon: FileSpreadsheetIcon, badgeClassName: "bg-green-600 text-white" },
  txt: { label: "TXT", icon: FileTextIcon, badgeClassName: "bg-slate-500 text-white" },
  md: { label: "MD", icon: FileTextIcon, badgeClassName: "bg-slate-500 text-white" },
};

for (const ext of IMAGE_EXTENSIONS) {
  TYPES[ext] = {
    label: ext.toUpperCase(),
    icon: FileImageIcon,
    badgeClassName: "bg-purple-500 text-white",
  };
}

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
    }
  );
}
