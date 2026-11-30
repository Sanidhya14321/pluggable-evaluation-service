import { LogIn, LogOut } from "lucide-react";

import { devLoginEnabled, signIn, signOut } from "@/auth";
import { getViewerSafe } from "@/lib/identity";
import { Button } from "./ui/primitives";

/** Signed-in state in the header. Roles shown are evalcore's, not the browser's. */
export async function AuthStatus() {
  const { viewer, error } = await getViewerSafe();
  if (viewer) {
    return (
      <form
        className="flex min-w-0 items-center gap-1 text-sm"
        action={async () => {
          "use server";
          await signOut({ redirectTo: "/" });
        }}
      >
        <span className="account-details" title={viewer.login}>
          <span className="block truncate font-semibold">{viewer.login}</span>
          <span className="block truncate text-xs text-muted-fg">{viewer.roles.filter((r) => r !== "viewer").join(", ") || "viewer"}</span>
        </span>
        <Button variant="ghost" type="submit" aria-label="Sign out">
          <LogOut aria-hidden="true" className="size-4" />
        </Button>
      </form>
    );
  }
  return (
    <div className="flex flex-wrap items-center gap-1 text-sm">
      {error ? <span className="hidden text-xs text-muted-fg xl:inline" title={error}>sign-in unavailable</span> : null}
      <form
        action={async () => {
          "use server";
          await signIn("github");
        }}
      >
        <Button variant="ghost" type="submit" className="site-signin whitespace-nowrap">
          <LogIn aria-hidden="true" className="size-4" /> Sign in
        </Button>
      </form>
      {devLoginEnabled ? (
        <form
          className="dev-login flex items-center gap-1"
          action={async (fd: FormData) => {
            "use server";
            await signIn("dev", { login: String(fd.get("login") ?? ""), redirectTo: "/" });
          }}
        >
          <label htmlFor="dev-login" className="sr-only">Dev login</label>
          <input id="dev-login" name="login" placeholder="dev login" className="w-24 rounded border border-border bg-bg px-1 text-xs" />
          <Button variant="ghost" type="submit">Dev sign-in</Button>
        </form>
      ) : null}
    </div>
  );
}
