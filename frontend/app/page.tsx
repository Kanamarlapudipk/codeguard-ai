import Link from "next/link";

function ShieldMark({ compact = false }: { compact?: boolean }) {
  return (
    <span className={`inline-grid place-items-center rounded-xl bg-violet-600 text-white ${compact ? "h-8 w-8" : "h-10 w-10"}`} aria-hidden="true">
      <svg width={compact ? 17 : 21} height={compact ? 17 : 21} viewBox="0 0 24 24" fill="none">
        <path d="M12 2.5 19 5v6.2c0 4.5-2.9 8.2-7 10.3-4.1-2.1-7-5.8-7-10.3V5l7-2.5Z" stroke="currentColor" strokeWidth="1.8" />
        <path d="m8.5 12 2.2 2.2 4.8-5" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
    </span>
  );
}

export default function LandingPage() {
  return (
    <main className="landing-shell min-h-screen overflow-hidden">
      <nav className="mx-auto flex max-w-7xl items-center justify-between px-5 py-5 lg:px-8" aria-label="Landing navigation">
        <Link href="/" className="flex items-center gap-3 font-semibold tracking-tight">
          <ShieldMark compact />
          <span>CodeGuard AI</span>
        </Link>
        <div className="hidden items-center gap-7 text-sm text-slate-600 dark:text-slate-300 md:flex">
          <a href="#product">Product</a>
          <a href="#workflow">Workflow</a>
          <a href="#security">Security</a>
        </div>
        <div className="flex items-center gap-2">
          <Link className="btn-secondary hidden sm:inline-flex" href="/login">Sign in</Link>
          <Link className="btn-primary" href="/login">Open workspace</Link>
        </div>
      </nav>

      <section className="mx-auto grid max-w-7xl items-center gap-12 px-5 py-16 lg:grid-cols-[0.86fr_1.14fr] lg:px-8 lg:py-24">
        <div>
          <div className="mb-6 inline-flex items-center gap-2 rounded-full border border-violet-200 bg-violet-50 px-3 py-1.5 text-xs font-semibold text-violet-700 dark:border-violet-900 dark:bg-violet-950 dark:text-violet-300">
            <span className="h-1.5 w-1.5 rounded-full bg-violet-500" />
            Multi-agent pull request review
          </div>
          <h1 className="max-w-xl text-5xl font-semibold leading-[1.05] tracking-tight text-slate-950 dark:text-white sm:text-6xl">
            Review code with
            <span className="block text-violet-600">greater confidence.</span>
          </h1>
          <p className="mt-6 max-w-xl text-lg leading-8 text-slate-600 dark:text-slate-300">
            Specialized agents inspect pull requests, validate findings and explain fixes before anything reaches your team.
          </p>
          <div className="mt-8 flex flex-wrap gap-3">
            <Link className="btn-primary h-12 px-5" href="/login">Start a review</Link>
            <a className="btn-secondary h-12 px-5" href="#product">Explore product</a>
          </div>
          <div className="mt-8 flex flex-wrap gap-x-6 gap-y-2 text-xs font-medium text-slate-500">
            <span>Structured findings</span>
            <span>Repository context</span>
            <span>Human approval</span>
          </div>
        </div>

        <div id="product" className="relative">
          <div className="absolute -inset-8 rounded-full bg-violet-400/10 blur-3xl" />
          <div className="relative overflow-hidden rounded-2xl border border-slate-200/80 bg-white shadow-[0_24px_80px_-28px_rgba(76,29,149,0.35)] dark:border-slate-800 dark:bg-slate-900">
            <div className="flex h-12 items-center justify-between border-b px-4 dark:border-slate-800">
              <div className="flex gap-1.5"><span className="h-2.5 w-2.5 rounded-full bg-slate-300 dark:bg-slate-700" /><span className="h-2.5 w-2.5 rounded-full bg-slate-300 dark:bg-slate-700" /><span className="h-2.5 w-2.5 rounded-full bg-slate-300 dark:bg-slate-700" /></div>
              <span className="text-xs text-slate-400">Pull request review</span>
              <span className="rounded-full bg-slate-100 px-2 py-1 text-[10px] font-semibold text-slate-600 dark:bg-slate-800 dark:text-slate-300">Example</span>
            </div>
            <div className="grid min-h-[390px] md:grid-cols-[170px_1fr]">
              <aside className="hidden border-r p-4 dark:border-slate-800 md:block">
                <p className="text-[10px] font-bold uppercase tracking-widest text-slate-400">Review</p>
                {["Overview", "Findings", "Agent activity"].map((item, index) => (
                  <div key={item} className={`mt-3 rounded-lg px-3 py-2 text-xs ${index === 1 ? "bg-violet-50 font-semibold text-violet-700 dark:bg-violet-950 dark:text-violet-300" : "text-slate-500"}`}>{item}</div>
                ))}
              </aside>
              <div className="p-5 sm:p-6">
                <div className="flex items-start justify-between gap-4">
                  <div><p className="text-xs text-slate-400">acme-platform / api</p><h2 className="mt-1 font-semibold">Harden authenticated request handling</h2></div>
                  <span className="rounded-md border px-2 py-1 text-[10px] font-semibold text-slate-500">OPEN</span>
                </div>
                <div className="mt-5 grid grid-cols-3 gap-2">
                  {[["Score", "84"], ["Findings", "3"], ["Agents", "6"]].map(([label, value]) => (
                    <div key={label} className="rounded-xl bg-slate-50 p-3 dark:bg-slate-950"><p className="text-[10px] text-slate-400">{label}</p><p className="mt-1 text-lg font-semibold">{value}</p></div>
                  ))}
                </div>
                <div className="mt-5 space-y-2">
                  {[
                    ["Security", "Untrusted redirect parameter", "High"],
                    ["Bug", "Missing timeout fallback", "Medium"],
                    ["Quality", "Long function responsibility", "Low"],
                  ].map(([agent, title, severity]) => (
                    <div key={title} className="flex items-center gap-3 rounded-xl border p-3 dark:border-slate-800">
                      <span className="grid h-8 w-8 shrink-0 place-items-center rounded-lg bg-violet-50 text-[10px] font-bold text-violet-700 dark:bg-violet-950 dark:text-violet-300">{agent.slice(0, 2).toUpperCase()}</span>
                      <div className="min-w-0 flex-1"><p className="truncate text-xs font-semibold">{title}</p><p className="mt-1 text-[10px] text-slate-400">{agent} agent</p></div>
                      <span className="text-[10px] font-semibold text-slate-500">{severity}</span>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>

      <section id="workflow" className="border-y bg-white/70 py-16 dark:bg-slate-950/70">
        <div className="mx-auto max-w-7xl px-5 lg:px-8">
          <p className="text-xs font-bold uppercase tracking-[0.24em] text-violet-600">One review workflow</p>
          <div className="mt-6 grid gap-4 md:grid-cols-3">
            {[
              ["01", "Ingest", "Pull request diffs and repository context are validated before analysis."],
              ["02", "Analyze", "Specialized agents inspect security, bugs, quality and performance."],
              ["03", "Review", "Findings are ranked, deduplicated and presented for human approval."],
            ].map(([number, title, copy]) => (
              <article key={title} className="rounded-2xl border bg-white p-6 dark:border-slate-800 dark:bg-slate-900">
                <span className="text-xs font-bold text-violet-600">{number}</span>
                <h2 className="mt-5 text-lg font-semibold">{title}</h2>
                <p className="mt-2 text-sm leading-6 text-slate-500">{copy}</p>
              </article>
            ))}
          </div>
        </div>
      </section>
    </main>
  );
}
