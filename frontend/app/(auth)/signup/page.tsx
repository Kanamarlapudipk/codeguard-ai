import Link from "next/link";

export default function SignupPage() {
  return (
    <main className="grid min-h-screen place-items-center p-5">
      <div className="card w-full max-w-md p-6">
        <Link href="/" className="font-bold">CodeGuard AI</Link>
        <h1 className="mt-6 text-2xl font-bold">Create account</h1>
        <p className="mt-3 text-sm text-slate-500">
          CodeGuard AI uses GitHub OAuth. No password is stored by this application.
        </p>
        <Link className="btn-primary mt-6 block w-full text-center" href="/login">
          Continue with GitHub
        </Link>
        <p className="mt-5 text-center text-sm text-slate-500">
          Already have an account? <Link className="text-violet-600" href="/login">Sign in</Link>
        </p>
      </div>
    </main>
  );
}
