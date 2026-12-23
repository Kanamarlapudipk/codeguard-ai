export type SessionUser = { id: string; username?: string; avatar_url?: string };

export async function getSession(): Promise<SessionUser> {
  const response = await fetch("/backend/api/v1/auth/session", {
    credentials: "include",
  });
  if (!response.ok) {
    const error = new Error("Not authenticated") as Error & { status: number };
    error.status = response.status;
    throw error;
  }
  return response.json() as Promise<SessionUser>;
}
