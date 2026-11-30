/**
 * CSRF guard for this app's write routes: the Origin header must name this host. The session
 * cookie is SameSite=Lax as well, so a cross-site form cannot carry it.
 */
export function sameOrigin(req: Request): boolean {
  const origin = req.headers.get("origin");
  const host = req.headers.get("x-forwarded-host") ?? req.headers.get("host");
  if (!origin || !host) return false;
  try {
    return new URL(origin).host === host;
  } catch {
    return false;
  }
}
