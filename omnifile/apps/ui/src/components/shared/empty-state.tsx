import * as React from "react";
import { motion } from "motion/react";

import { fadeInUp, scaleIn, staggerContainer } from "@/lib/motion";
import { cn } from "@/lib/utils";

interface EmptyStateProps extends Omit<React.ComponentProps<typeof motion.div>, "title"> {
  icon?: React.ReactNode;
  title: string;
  description?: React.ReactNode;
  action?: React.ReactNode;
}

/**
 * A neutral "nothing here yet" container -- empty library, no search
 * results. Distinct from ErrorState: nothing went wrong, there's just
 * nothing to show. Used app-wide (Home, Search, Ask, Library), so the
 * visual-overhaul pass touches this once rather than per-screen: a soft
 * filled surface (no dashed wireframe border -- that read as "placeholder,"
 * not "considered state"), a slightly larger icon with a subtle glow ring,
 * and a fade/rise entrance so it never just snaps into view.
 */
export function EmptyState({
  icon,
  title,
  description,
  action,
  className,
  ...props
}: EmptyStateProps) {
  return (
    <motion.div
      data-slot="empty-state"
      role="status"
      variants={staggerContainer}
      initial="hidden"
      animate="visible"
      className={cn(
        "flex flex-col items-center justify-center gap-3 rounded-2xl bg-muted/30 px-6 py-16 text-center",
        className
      )}
      {...props}
    >
      {icon && (
        <motion.div
          variants={scaleIn}
          className="flex size-14 items-center justify-center rounded-full bg-primary/10 text-primary shadow-[var(--shadow-glow)] [&_svg]:size-6"
        >
          {icon}
        </motion.div>
      )}
      <motion.div variants={fadeInUp} className="space-y-1">
        <p className="text-sm font-medium text-foreground">{title}</p>
        {description && <p className="max-w-sm text-sm text-muted-foreground">{description}</p>}
      </motion.div>
      {action && <motion.div variants={fadeInUp}>{action}</motion.div>}
    </motion.div>
  );
}
