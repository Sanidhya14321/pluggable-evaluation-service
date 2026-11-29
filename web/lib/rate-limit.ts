/**
 * Sliding one-minute window, in memory. On Vercel each function instance has its own memory,
 * so this bounds a single instance; the platform-wide limit is a Vercel WAF rate-limit rule
 * on /api/assistant/* (docs/SECURITY.md records both).
 */
const hits = new Map<string, number[]>();

export function allow(key: string, perMinute: number, now = Date.now()): { ok: boolean; retryAfter: number } {
  const recent = (hits.get(key) ?? []).filter((t) => t > now - 60_000);
  if (recent.length >= perMinute) {
    hits.set(key, recent);
    return { ok: false, retryAfter: Math.max(1, Math.ceil((recent[0]! + 60_000 - now) / 1000)) };
  }
  recent.push(now);
  hits.set(key, recent);
  if (hits.size > 10_000) hits.clear(); // bound memory under abuse
  return { ok: true, retryAfter: 0 };
}
