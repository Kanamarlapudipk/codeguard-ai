"use client";

export default function ErrorPage({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  return <div className="card p-6" role="alert"><h1 className="text-lg font-bold">Something went wrong</h1><p className="mt-2 text-sm text-slate-500">{error.message}</p><button className="btn-primary mt-4" onClick={reset}>Try again</button></div>;
}
