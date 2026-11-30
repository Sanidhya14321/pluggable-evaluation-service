/**
 * Sign-in (Auth.js v5). GitHub OAuth identifies the person; evalcore decides their roles.
 *
 * The browser only ever holds Auth.js's session cookie: an encrypted JWT, httpOnly, Secure (on
 * https), SameSite=Lax. It carries the GitHub login and nothing else. The evalcore access token
 * (15 minutes) is minted server-side from that login by lib/identity.ts and never leaves the
 * server; the session cookie is what lets the server mint a fresh one ("refresh").
 *
 * E2E_DEV_LOGIN=1 adds a username-only provider for automated tests. It refuses to exist on
 * Vercel, in production builds served with EVAL_ENV=prod, or without the explicit flag.
 */
import NextAuth from "next-auth";
import Credentials from "next-auth/providers/credentials";
import GitHub from "next-auth/providers/github";

const LOGIN = /^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$/;

export const devLoginEnabled =
  process.env.E2E_DEV_LOGIN === "1" && !process.env.VERCEL && process.env.EVAL_ENV !== "prod";

const providers = [
  GitHub,
  ...(devLoginEnabled
    ? [
        Credentials({
          id: "dev",
          name: "Dev login (tests only)",
          credentials: { login: { label: "GitHub login" } },
          authorize: (c) => {
            const login = String(c?.login ?? "");
            return LOGIN.test(login) ? { id: login, name: login } : null;
          },
        }),
      ]
    : []),
];

export const { handlers, auth, signIn, signOut } = NextAuth({
  providers,
  // Our own page, styled by the app and allowed by its CSP (the built-in one is blocked by it).
  pages: { signIn: "/signin" },
  session: { strategy: "jwt", maxAge: 8 * 60 * 60 },
  trustHost: true,
  callbacks: {
    jwt({ token, account, profile, user }) {
      if (account?.provider === "github" && profile && typeof profile.login === "string") token.login = profile.login;
      if (account?.provider === "dev" && user?.id) token.login = user.id;
      return token;
    },
    session({ session, token }) {
      return { ...session, login: typeof token.login === "string" && LOGIN.test(token.login) ? token.login : undefined };
    },
  },
});

declare module "next-auth" {
  interface Session {
    login?: string | undefined;
  }
}
