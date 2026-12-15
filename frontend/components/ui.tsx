import type { ReactNode } from "react";

export function Spinner({ label = "Loading" }: { label?: string }) {
  return <div className="flex items-center gap-2 text-sm text-slate-500" role="status"><span className="h-4 w-4 animate-spin rounded-full border-2 border-slate-300 border-t-violet-600" />{label}…</div>;
}

export function ErrorState({ title = "Unable to load", message, retry }: { title?: string; message: string; retry?: () => void }) {
  return <div className="card p-5" role="alert"><h2 className="font-semibold">{title}</h2><p className="mt-1 text-sm text-slate-500">{message}</p>{retry && <button className="btn-secondary mt-4" onClick={retry}>Try again</button>}</div>;
}

export function EmptyState({ title, description, action }: { title: string; description: string; action?: ReactNode }) {
  return <div className="card flex min-h-48 flex-col items-center justify-center p-8 text-center"><div className="mb-3 h-10 w-10 rounded-full bg-violet-50 dark:bg-violet-950" /><h2 className="font-semibold">{title}</h2><p className="mt-1 max-w-md text-sm text-slate-500">{description}</p>{action && <div className="mt-4">{action}</div>}</div>;
}
