import { useState } from "react";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { useLibraryStore } from "@/features/library/state/library-store";
import { useSearchFilterDefinitions } from "@/features/search/hooks/use-search-results";
import {
  FILE_TYPE_FILTER_OPTIONS,
  extensionsForCategory,
  type FileTypeCategory,
} from "@/features/search/lib/file-type";
import type { FilterClause, FilterField } from "@/lib/api/types";

interface SearchFiltersPanelProps {
  value: FilterClause[];
  onValueChange: (value: FilterClause[]) => void;
}

/** Replaces a field's clause in `filters` (or removes it when `clause` is
 * null) -- one clause per field, never appended duplicates. */
function patchFilter(filters: FilterClause[], field: string, clause: FilterClause | null): FilterClause[] {
  const rest = filters.filter((f) => f.field !== field);
  return clause ? [...rest, clause] : rest;
}

function clauseFor(filters: FilterClause[], field: string): FilterClause | undefined {
  return filters.find((f) => f.field === field);
}

/** Search's extensible filter panel -- renders itself from GET
 * /search/filters (useSearchFilterDefinitions) rather than hardcoding which
 * fields exist, so a new backend filter field needs no frontend change here
 * beyond, at most, a new case for a genuinely new valueType. Extension's
 * checkboxes still group by file-type.ts's category taxonomy for display
 * (PDF/Word/Images/...), converting to a flat extension list only when
 * writing the clause -- the one field with a friendlier grouping than its
 * raw options. source_type is deliberately not rendered here: it applies
 * through its own separate sourceType mechanism (see
 * modules/shared/schemas.py's Query.source_type), and was already retired
 * from the Search UI in favor of this richer filter's Images category. */
export function SearchFiltersPanel({ value, onValueChange }: SearchFiltersPanelProps) {
  const { data } = useSearchFilterDefinitions();
  const fields = (data?.filters ?? []).filter((f) => f.field !== "source_type");

  const toggleExtensionCategory = (category: FileTypeCategory, checked: boolean) => {
    const current = clauseFor(value, "extension");
    const currentExtensions = new Set((current?.value as string[] | undefined) ?? []);
    for (const ext of extensionsForCategory(category)) {
      if (checked) currentExtensions.add(ext);
      else currentExtensions.delete(ext);
    }
    const next = currentExtensions.size
      ? { field: "extension" as const, operator: "in" as const, value: [...currentExtensions] }
      : null;
    onValueChange(patchFilter(value, "extension", next));
  };

  const selectedExtensions = new Set((clauseFor(value, "extension")?.value as string[] | undefined) ?? []);
  const isCategorySelected = (category: FileTypeCategory) =>
    extensionsForCategory(category).length > 0 &&
    extensionsForCategory(category).every((ext) => selectedExtensions.has(ext));

  const label = value.length === 0 ? "All types" : `${value.length} filter${value.length > 1 ? "s" : ""}`;

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="outline" size="sm">
          {label}
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="w-64">
        {fields.map((field, i) => (
          <div key={field.field}>
            {i > 0 && <DropdownMenuSeparator />}
            <DropdownMenuLabel>{field.label}</DropdownMenuLabel>
            {field.field === "extension" ? (
              <>
                {FILE_TYPE_FILTER_OPTIONS.map((option) =>
                  option.disabled ? (
                    <Tooltip key={option.label}>
                      <TooltipTrigger asChild>
                        {/* Not interactive: disabled items shouldn't fire
                         * onCheckedChange, and this row has no real category
                         * behind it. */}
                        <div>
                          <DropdownMenuCheckboxItem checked={false} disabled onSelect={(e) => e.preventDefault()}>
                            {option.label}
                          </DropdownMenuCheckboxItem>
                        </div>
                      </TooltipTrigger>
                      <TooltipContent>{option.disabledReason}</TooltipContent>
                    </Tooltip>
                  ) : (
                    <DropdownMenuCheckboxItem
                      key={option.label}
                      checked={isCategorySelected(option.category)}
                      onCheckedChange={(checked) => toggleExtensionCategory(option.category, checked === true)}
                      onSelect={(e) => e.preventDefault()}
                    >
                      {option.label}
                    </DropdownMenuCheckboxItem>
                  )
                )}
              </>
            ) : field.valueType === "integer" ? (
              <RangeControl field={field} value={value} onValueChange={onValueChange} kind="number" />
            ) : field.valueType === "datetime" ? (
              <RangeControl field={field} value={value} onValueChange={onValueChange} kind="date" />
            ) : field.valueType === "path_prefix" ? (
              <FolderControl value={value} onValueChange={onValueChange} />
            ) : null}
          </div>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

interface RangeControlProps {
  field: FilterField;
  value: FilterClause[];
  onValueChange: (value: FilterClause[]) => void;
  kind: "number" | "date";
}

/** min/max pair for an INTEGER or DATETIME field -- collapses to a single
 * clause: `between` when both bounds are set, `gte`/`lte` when only one is. */
function RangeControl({ field, value, onValueChange, kind }: RangeControlProps) {
  const current = clauseFor(value, field.field);
  const [low, high] =
    current?.operator === "between"
      ? (current.value as [unknown, unknown])
      : current?.operator === "gte"
        ? [current.value, undefined]
        : current?.operator === "lte"
          ? [undefined, current.value]
          : [undefined, undefined];

  const commit = (nextLow: string, nextHigh: string) => {
    const l = nextLow === "" ? undefined : kind === "number" ? Number(nextLow) : nextLow;
    const h = nextHigh === "" ? undefined : kind === "number" ? Number(nextHigh) : nextHigh;
    let clause: FilterClause | null = null;
    if (l !== undefined && h !== undefined) {
      clause = { field: field.field, operator: "between", value: [l, h] };
    } else if (l !== undefined) {
      clause = { field: field.field, operator: "gte", value: l };
    } else if (h !== undefined) {
      clause = { field: field.field, operator: "lte", value: h };
    }
    onValueChange(patchFilter(value, field.field, clause));
  };

  const [lowText, setLowText] = useState(low === undefined ? "" : String(low));
  const [highText, setHighText] = useState(high === undefined ? "" : String(high));

  return (
    <div className="flex items-center gap-1.5 px-2 py-1.5">
      <Input
        type={kind}
        placeholder="Min"
        value={lowText}
        onChange={(e) => setLowText(e.target.value)}
        onBlur={() => commit(lowText, highText)}
        className="h-7 text-xs"
      />
      <span className="text-muted-foreground text-xs">to</span>
      <Input
        type={kind}
        placeholder="Max"
        value={highText}
        onChange={(e) => setHighText(e.target.value)}
        onBlur={() => commit(lowText, highText)}
        className="h-7 text-xs"
      />
    </div>
  );
}

interface FolderControlProps {
  value: FilterClause[];
  onValueChange: (value: FilterClause[]) => void;
}

/** Sourced from Library's own store, not the discovery endpoint's options --
 * there is no first-class folder entity server-side (see
 * filter_registry.py's "folder" entry), so the frontend is the only place
 * that knows what folders exist. */
function FolderControl({ value, onValueChange }: FolderControlProps) {
  const sources = useLibraryStore((s) => s.sources);
  const current = clauseFor(value, "folder");
  const selectedPath = current?.value as string | undefined;

  if (sources.length === 0) {
    return <p className="text-muted-foreground px-2 py-1.5 text-xs">No folders indexed yet.</p>;
  }

  const select = (path: string | null) => {
    const clause: FilterClause | null = path ? { field: "folder", operator: "prefix", value: path } : null;
    onValueChange(patchFilter(value, "folder", clause));
  };

  return (
    <>
      <DropdownMenuCheckboxItem
        checked={selectedPath === undefined}
        onCheckedChange={() => select(null)}
        onSelect={(e) => e.preventDefault()}
      >
        Any folder
      </DropdownMenuCheckboxItem>
      {sources.map((source) => (
        <DropdownMenuCheckboxItem
          key={source.id}
          checked={selectedPath === source.path}
          onCheckedChange={() => select(source.path)}
          onSelect={(e) => e.preventDefault()}
        >
          {source.displayName}
        </DropdownMenuCheckboxItem>
      ))}
    </>
  );
}
