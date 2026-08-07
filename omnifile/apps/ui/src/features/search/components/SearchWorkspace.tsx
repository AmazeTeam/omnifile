import * as React from "react";
import { useDefaultLayout } from "react-resizable-panels";

import { ResizableHandle, ResizablePanel, ResizablePanelGroup } from "@/components/ui/resizable";

interface SearchWorkspaceProps {
  resultsPane: React.ReactNode;
  inspectorPane: React.ReactNode;
}

/**
 * One bordered container, one internal separator -- not two floating
 * cards. See docs/DESIGN_PRINCIPLES.md, "One workspace, not dashboards."
 * The split position persists across sessions via react-resizable-panels'
 * own layout-storage hook (localStorage) -- the design review asked for
 * this to be supported, not necessarily built with custom code.
 */
export function SearchWorkspace({ resultsPane, inspectorPane }: SearchWorkspaceProps) {
  const { defaultLayout, onLayoutChanged } = useDefaultLayout({
    id: "search-workspace",
    storage: typeof window !== "undefined" ? window.localStorage : undefined,
  });

  return (
    <div className="min-h-0 flex-1 overflow-hidden rounded-2xl border border-border bg-card shadow-[var(--shadow-md)]">
      <ResizablePanelGroup defaultLayout={defaultLayout} onLayoutChanged={onLayoutChanged}>
        <ResizablePanel id="results" defaultSize="42" minSize="28" maxSize="60">
          {resultsPane}
        </ResizablePanel>
        <ResizableHandle withHandle />
        <ResizablePanel id="inspector" minSize="30">
          {inspectorPane}
        </ResizablePanel>
      </ResizablePanelGroup>
    </div>
  );
}
