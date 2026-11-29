export function GET() {
  return Response.json({
    ok: true,
    git_sha: process.env.VERCEL_GIT_COMMIT_SHA || "local",
  }, { headers: { "Cache-Control": "no-store" } });
}
