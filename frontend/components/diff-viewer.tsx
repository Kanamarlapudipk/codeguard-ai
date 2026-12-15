type Props = { diff?: string; before?: string; after?: string };

export function DiffViewer({ diff, before, after }: Props) {
  const rows = diff ? diff.split("\n") : [
    ...(before ? before.split("\n").map((line) => `- ${line}`) : []),
    ...(after ? after.split("\n").map((line) => `+ ${line}`) : [])
  ];
  if (!rows.length) return <p className="p-4 text-sm text-slate-500">No diff is available for this finding.</p>;
  return <div className="overflow-x-auto rounded-lg bg-slate-950 font-mono text-xs" aria-label="Code diff"><pre className="min-w-[560px] p-4">{rows.map((line,i)=><div key={i} className={line.startsWith("+")?"text-emerald-300":line.startsWith("-")?"text-red-300":line.startsWith("@")?"text-sky-300":"text-slate-300"}>{line}</div>)}</pre></div>;
}
