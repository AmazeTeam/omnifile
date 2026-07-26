import { FolderPlusIcon } from "lucide-react";
import { useNavigate } from "react-router-dom";

import { EmptyState } from "@/components/shared/empty-state";
import { Button } from "@/components/ui/button";
import { useLibrary } from "@/features/library/hooks/use-library";
import { useBackendModeStore } from "@/lib/api/backend-mode";

interface NoIndexedContentEmptyStateProps {
  className?: string;
}

/**
 * Shared by Search and Ask -- both need the same "there's nothing to search/
 * ask over yet" state, and it must stay consistent with what Library itself
 * can do: desktop opens the real folder picker directly (useLibrary's
 * addFolder, the same action Library's own empty state and toolbar button
 * use); cloud has no picker -- indexing is connect-a-Drive-folder-in-Settings
 * then start indexing from Library's CloudIndexPanel, so the honest CTA
 * there is "Go to Library", matching CloudIndexPanel's own copy for the
 * equivalent state.
 */
export function NoIndexedContentEmptyState({ className }: NoIndexedContentEmptyStateProps) {
  const cloudModeEnabled = useBackendModeStore((s) => s.cloudModeEnabled);
  const navigate = useNavigate();
  const { addFolder } = useLibrary();

  if (cloudModeEnabled) {
    return (
      <EmptyState
        className={className}
        title="No documents indexed yet"
        description="Connect and index a Google Drive folder to get started."
        action={
          <Button size="sm" onClick={() => navigate("/library")}>
            Go to Library
          </Button>
        }
      />
    );
  }

  return (
    <EmptyState
      className={className}
      title="No documents indexed yet"
      description="Add a folder to get started."
      action={
        <Button size="sm" onClick={() => void addFolder()}>
          <FolderPlusIcon aria-hidden="true" />
          Add Folder
        </Button>
      }
    />
  );
}
