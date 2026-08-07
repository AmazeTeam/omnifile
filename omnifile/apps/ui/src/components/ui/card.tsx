import * as React from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { motion } from "motion/react";
import { Slot } from "radix-ui";

import { cardHover } from "@/lib/motion";
import { cn } from "@/lib/utils";

/**
 * No `Card` primitive existed before the visual-overhaul pass -- every
 * card-like surface (StatCard, QuickActionCard, SuggestedQueryChip,
 * IndexingControlPanel, AskAboutCard) hand-built
 * `rounded-lg border border-border/60 bg-card`. This is the one shared
 * recipe, exported both as the `Card` component (for static containers)
 * and as `cardVariants` (for callers that need the same look on a
 * different element -- a `Link`, a `button` -- same reason `buttonVariants`
 * is exported separately from `Button`, see components/ui/button.tsx).
 *
 * No border by default (brief: "use far fewer borders -- shadows and
 * spacing instead"); `interactive` opts into the hover lift + glow, driven
 * by motion.ts's `cardHover` variant rather than a bare CSS transition, so
 * every interactive card in the app shares the same feel.
 */
const cardVariants = cva("rounded-xl bg-card text-card-foreground shadow-[var(--shadow-sm)]", {
  variants: {
    interactive: {
      true: "cursor-pointer transition-shadow duration-base ease-standard hover:shadow-[var(--shadow-xl),var(--shadow-glow)]",
      false: "",
    },
  },
  defaultVariants: {
    interactive: false,
  },
});

const MotionSlot = motion.create(Slot.Root);

function Card({
  className,
  interactive = false,
  asChild = false,
  ...props
}: React.ComponentProps<typeof motion.div> &
  VariantProps<typeof cardVariants> & {
    asChild?: boolean;
  }) {
  const Comp = asChild ? MotionSlot : motion.div;

  return (
    <Comp
      data-slot="card"
      className={cn(cardVariants({ interactive, className }))}
      initial="rest"
      whileHover={interactive ? "hover" : undefined}
      variants={interactive ? cardHover : undefined}
      {...props}
    />
  );
}

function CardHeader({ className, ...props }: React.ComponentProps<"div">) {
  return (
    <div data-slot="card-header" className={cn("flex flex-col gap-1.5 p-5", className)} {...props} />
  );
}

function CardContent({ className, ...props }: React.ComponentProps<"div">) {
  return <div data-slot="card-content" className={cn("px-5 pb-5", className)} {...props} />;
}

function CardFooter({ className, ...props }: React.ComponentProps<"div">) {
  return (
    <div
      data-slot="card-footer"
      className={cn("flex items-center gap-2 px-5 pb-5", className)}
      {...props}
    />
  );
}

export { Card, CardContent, CardFooter, CardHeader, cardVariants };
