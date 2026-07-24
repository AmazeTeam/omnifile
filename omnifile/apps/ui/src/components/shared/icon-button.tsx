import * as React from "react";

import { Button, type buttonVariants } from "@/components/ui/button";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import type { VariantProps } from "class-variance-authority";

type IconButtonSize = "icon-xs" | "icon-sm" | "icon" | "icon-lg";

interface IconButtonProps
  extends
    Omit<React.ComponentProps<"button">, "size">,
    Pick<VariantProps<typeof buttonVariants>, "variant"> {
  /**
   * Accessible name for the button. Required: an icon-only control with no
   * visible text is invisible to assistive tech without one. Doubles as the
   * tooltip label unless `tooltip` overrides it.
   */
  label: string;
  size?: IconButtonSize;
  /** Set to `false` to suppress the hover tooltip (label is still applied as aria-label). */
  tooltip?: boolean;
}

/**
 * A Button constrained to icon-only use, with the accessible name enforced
 * at the type level rather than left to callers to remember.
 */
export function IconButton({
  label,
  size = "icon",
  variant = "ghost",
  tooltip = true,
  children,
  ...props
}: IconButtonProps) {
  const button = (
    <Button variant={variant} size={size} aria-label={label} {...props}>
      {children}
    </Button>
  );

  if (!tooltip) return button;

  return (
    <Tooltip>
      <TooltipTrigger asChild>{button}</TooltipTrigger>
      <TooltipContent>{label}</TooltipContent>
    </Tooltip>
  );
}
