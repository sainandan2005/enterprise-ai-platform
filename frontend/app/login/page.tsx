"use client";

import { useState, type FormEvent } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { Button } from "@/components/ui/Button";
import { Input } from "@/components/ui/Input";
import DotGrid from "@/components/DotGrid";

/**
 * /login — ex-auth-form-card: canvas-soft card with form-input primitives,
 * single black pill CTA (the only primary CTA on the page).
 */
function LoginForm() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    setLoading(true);

    try {
      const response = await fetch("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, password }),
      });
      const payload = await response.json().catch(() => null);

      if (!response.ok || !payload?.success) {
        setError(payload?.error?.message ?? "Invalid email or password.");
        return;
      }

      const next = searchParams.get("next") ?? "/chat";
      router.replace(next.startsWith("/") ? next : "/chat");
      router.refresh();
    } catch {
      setError("Unable to reach the authentication service.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <form
      onSubmit={handleSubmit}
      className="flex w-full max-w-sm flex-col gap-4 rounded-lg bg-canvas-soft p-8 shadow-level-1"
    >
      <div className="mb-2 flex flex-col gap-2">
        <span className="eyebrow">Enterprise AI Platform</span>
        <h1 className="display-md">Sign in to your workspace.</h1>
        <p className="text-sm leading-5 tracking-body-sm text-body">
          Use your organization credentials to continue.
        </p>
      </div>

      <Input
        label="Email"
        name="email"
        type="email"
        autoComplete="email"
        placeholder="you@company.com"
        value={email}
        onChange={(event) => setEmail(event.target.value)}
        required
      />
      <Input
        label="Password"
        name="password"
        type="password"
        autoComplete="current-password"
        placeholder="••••••••"
        value={password}
        onChange={(event) => setPassword(event.target.value)}
        required
      />

      {error && (
        <p className="rounded-sm bg-error-soft px-3 py-2 text-sm leading-5 text-error-deep">
          {error}
        </p>
      )}

      <Button
        type="submit"
        variant="primary"
        fullWidth
        loading={loading}
        className="mt-2"
      >
        Sign in
      </Button>
    </form>
  );
}

export default function LoginPage() {
  return (
    <main className="relative flex min-h-screen items-center justify-center overflow-hidden px-4">
      {/* Interactive dot grid backdrop — pointer-reactive, click for shockwave. */}
      <div aria-hidden className="absolute inset-0 -z-10">
        <DotGrid
          dotSize={5}
          gap={24}
          baseColor="#94a3b8"
          activeColor="#0f172a"
          proximity={130}
          shockRadius={280}
          shockStrength={4}
        />
      </div>
      <Suspense fallback={null}>
        <LoginForm />
      </Suspense>
    </main>
  );
}
