import { LockKeyhole, LogIn } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";

import { signIn } from "@/auth";
import { About, REPO_URL } from "@/components/about";
import { Button, Card } from "@/components/ui/primitives";

export const metadata: Metadata = { title: "Sign in" };

/** Only same-site paths may be a callback: never an open redirect. */
function safeCallback(raw: string | string[] | undefined): string {
  const v = Array.isArray(raw) ? raw[0] : raw;
  return v && v.startsWith("/") && !v.startsWith("//") ? v : "/";
}

export default async function SignInPage({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const sp = await searchParams;
  const callbackUrl = safeCallback(sp.callbackUrl);
  const failed = typeof sp.error === "string";
  return (
    <div className="mx-auto flex max-w-4xl flex-col gap-10 py-3 sm:py-8">
      <Card className="mx-auto flex w-full max-w-md flex-col items-start gap-5 p-5 sm:p-8">
        <span className="grid size-12 place-items-center rounded-xl bg-accent-soft text-link">
          <LockKeyhole aria-hidden="true" className="size-6" />
        </span>
        <div className="flex flex-col gap-1">
          <h1 className="text-2xl font-bold tracking-tight sm:text-3xl">Sign in to evalcore</h1>
          <p className="text-sm text-muted-fg">
            Use GitHub to sign in. Evalcore assigns your role and permissions.
          </p>
        </div>
        {failed ? (
          <p role="alert" className="w-full rounded-md bg-fail-bg p-2 text-sm text-fail-fg">
            Sign-in did not complete. Try again.
          </p>
        ) : null}
        <form
          className="w-full"
          action={async () => {
            "use server";
            await signIn("github", { redirectTo: callbackUrl });
          }}
        >
          <Button type="submit" variant="primary" className="w-full">
            <LogIn aria-hidden="true" className="size-4" /> Continue with GitHub
          </Button>
        </form>
        <p className="text-xs text-muted-fg">
          Sign in to review and publish test sets, start runs, or chat in the playground. See the{" "}
          <a href={REPO_URL} rel="noreferrer">
            project README
          </a>
          . <Link href="/">Back to home</Link>.
        </p>
      </Card>
      <About compact />
    </div>
  );
}
