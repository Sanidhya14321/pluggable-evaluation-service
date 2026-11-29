import { getServerSession } from "next-auth";
import GitHubProvider from "next-auth/providers/github";

function isReviewer(id) {
  const reviewers = (process.env.GITHUB_REVIEWER_IDS || "")
    .split(",").map((value) => value.trim()).filter(Boolean);
  return reviewers.includes(id);
}

export const authOptions = {
  secret: process.env.NEXTAUTH_SECRET,
  providers: [
    GitHubProvider({
      clientId: process.env.GITHUB_ID,
      clientSecret: process.env.GITHUB_SECRET,
    }),
  ],
  callbacks: {
    async signIn({ account }) {
      return account?.provider === "github" && isReviewer(account.providerAccountId);
    },
    async session({ session, token }) {
      if (isReviewer(token.sub)) session.user.id = token.sub;
      return session;
    },
  },
};

export function session() {
  return getServerSession(authOptions);
}

export function upstream(name) {
  const url = new URL(process.env[name]);
  if (url.username || url.password || url.pathname !== "/" || url.search || url.hash) {
    throw new Error("Expected a service origin");
  }
  const local = ["127.0.0.1", "localhost"].includes(url.hostname);
  if (url.protocol !== "https:" && !(local && process.env.EVAL_WEB_LOCAL === "1")) {
    throw new Error("Service origins require HTTPS");
  }
  return url;
}
