export function PageHeader({
  title,
  description,
  chip,
}: {
  title: string;
  description: string;
  chip?: string;
}) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-3">
      <div className="space-y-1">
        <h1 className="text-xl font-semibold tracking-tight">{title}</h1>
        <p className="text-sm text-muted-foreground">{description}</p>
      </div>
      {chip ? (
        <span className="rounded-full border bg-background px-2.5 py-1 text-xs text-muted-foreground">{chip}</span>
      ) : null}
    </div>
  );
}
