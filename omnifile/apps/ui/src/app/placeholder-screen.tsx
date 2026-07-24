interface PlaceholderScreenProps {
  title: string;
  note: string;
}

/**
 * Stand-in for a route until its wireframe is approved. Deliberately inert:
 * no layout decisions, no fixture data rendered -- just proof the route,
 * nav, and shell wire up correctly end to end.
 */
export function PlaceholderScreen({ title, note }: PlaceholderScreenProps) {
  return (
    <div className="flex h-full flex-col items-center justify-center gap-2 p-8 text-center">
      <h1 className="text-xl font-semibold text-foreground">{title}</h1>
      <p className="max-w-sm text-sm text-muted-foreground">{note}</p>
    </div>
  );
}
