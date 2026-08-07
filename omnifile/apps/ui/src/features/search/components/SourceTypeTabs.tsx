import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import type { SourceTypeFilter } from "@/features/search/state/search-store";

interface SourceTypeTabsProps {
  value: SourceTypeFilter;
  onValueChange: (value: SourceTypeFilter) => void;
}

/** Filters Search results by what actually indexed them: a document's own
 * text vs. text derived from an image (VLM caption/OCR). Scoped to what the
 * backend really distinguishes today -- no Video/Audio/Code tabs, since
 * those content types aren't indexed at all yet. */
export function SourceTypeTabs({ value, onValueChange }: SourceTypeTabsProps) {
  return (
    <Tabs value={value} onValueChange={(v) => onValueChange(v as SourceTypeFilter)}>
      <TabsList>
        <TabsTrigger value="all">All</TabsTrigger>
        <TabsTrigger value="document">Documents</TabsTrigger>
        <TabsTrigger value="image">Images</TabsTrigger>
      </TabsList>
    </Tabs>
  );
}
