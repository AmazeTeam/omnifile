"use client";

import * as React from "react";
import { Collapsible as CollapsiblePrimitive } from "radix-ui";
import { ChevronDownIcon } from "lucide-react";

import { cn } from "@/lib/utils";

/** Collapse/expand section (e.g. "Advanced" settings, "Evidence-based
 * sources (N)"). Built on Radix's Collapsible so aria-expanded/aria-controls
 * and the open/close state machine come for free instead of being
 * hand-rolled per usage -- this replaced three independent copies of the
 * same useState + ChevronDownIcon pattern (Settings' "Advanced" section,
 * Library's indexing "Settings" panel, Ask's evidence sources). */
function Disclosure({ ...props }: React.ComponentProps<typeof CollapsiblePrimitive.Root>) {
  return <CollapsiblePrimitive.Root data-slot="disclosure" {...props} />;
}

function DisclosureTrigger({
  className,
  children,
  ...props
}: React.ComponentProps<typeof CollapsiblePrimitive.Trigger>) {
  return (
    <CollapsiblePrimitive.Trigger
      data-slot="disclosure-trigger"
      className={cn(
        "group/disclosure-trigger inline-flex items-center gap-1.5 text-left",
        className
      )}
      {...props}
    >
      {children}
      <ChevronDownIcon
        className="size-3.5 shrink-0 transition-transform duration-base ease-standard group-data-open/disclosure-trigger:rotate-180"
        aria-hidden="true"
      />
    </CollapsiblePrimitive.Trigger>
  );
}

function DisclosureContent({
  className,
  ...props
}: React.ComponentProps<typeof CollapsiblePrimitive.Content>) {
  return (
    <CollapsiblePrimitive.Content
      data-slot="disclosure-content"
      className={cn(
        "overflow-hidden data-open:animate-in data-open:fade-in-0 data-closed:animate-out data-closed:fade-out-0",
        className
      )}
      {...props}
    />
  );
}

export { Disclosure, DisclosureTrigger, DisclosureContent };
