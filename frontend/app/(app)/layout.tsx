import { Shell } from "@/components/shell";
import { AuthProvider, SignInGate } from "@/components/auth-provider";

export default function AppLayout({ children }: { children: React.ReactNode }) {
  return (
    <AuthProvider>
      <SignInGate>
        <Shell>{children}</Shell>
      </SignInGate>
    </AuthProvider>
  );
}
