import * as React from "react";
import { AlertTriangleIcon } from "lucide-react";
import { motion } from "motion/react";

import { fadeInUp, scaleIn, staggerContainer } from "@/lib/motion";
import { cn } from "@/lib/utils";

interface ErrorStateProps extends Omit<React.ComponentProps<typeof motion.div>, "title"> {
  icon?: React.ReactNode;
  title: string;
  description?: React.ReactNode;
  action?: React.ReactNode;
}

/**
 * Something failed -- backend unavailable, indexing failure, a query that
 * errored. Distinct from EmptyState: this is a fault, and should usually
 * offer a retry action. Same visual-overhaul treatment as EmptyState (soft
 * filled surface, larger icon, fade/rise entrance), destructive-toned.
 */
export function ErrorState({
  icon,
  title,
  description,
  action,
  className,
  ...props
}: ErrorStateProps) {
  return (
    <motion.div
      data-slot="error-state"
      role="alert"
      variants={staggerContainer}
      initial="hidden"
      animate="visible"
      className={cn(
        "flex flex-col items-center justify-center gap-3 rounded-2xl bg-destructive/5 px-6 py-16 text-center",
        className
      )}
      {...props}
    >
      <motion.div
        variants={scaleIn}
        className="flex size-14 items-center justify-center rounded-full bg-destructive/10 text-destructive [&_svg]:size-6"
      >
        {icon ?? <AlertTriangleIcon aria-hidden="true" />}
      </motion.div>
      <motion.div variants={fadeInUp} className="space-y-1">
        <p className="text-sm font-medium text-foreground">{title}</p>
        {description && <p className="max-w-sm text-sm text-muted-foreground">{description}</p>}
      </motion.div>
      {action && <motion.div variants={fadeInUp}>{action}</motion.div>}
    </motion.div>
  );
}
