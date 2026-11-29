import { session, upstream } from "../../../lib/auth.js";

const reportPaths = [
  /^(runs|releases)$/,
  /^(runs|releases)\/[a-f0-9]{12}$/,
  /^runs\/[a-f0-9]{12}\/(checks|cases)\/[A-Za-z0-9_.-]+$/,
];

export async function GET(request, { params }) {
  const { report = ["runs"] } = await params;
  const path = report.join("/");
  if (!reportPaths.some((pattern) => pattern.test(path)) || report.some((p) => /^\.{1,2}$/.test(p))) {
    return new Response("Report not found", { status: 404 });
  }
  if (!(await session())?.user?.id) {
    const login = new URL("/api/auth/signin", request.url);
    login.searchParams.set("callbackUrl", `/ui/${path}`);
    return Response.redirect(login);
  }
  try {
    const backend = upstream("NEXT_PUBLIC_API_BASE_URL");
    const response = await fetch(new URL(`/ui/${report.map(encodeURIComponent).join("/")}`, backend), {
      headers: { Authorization: `Bearer ${process.env.EVAL_READER_API_KEY}` },
      redirect: "error",
      cache: "no-store",
      signal: AbortSignal.timeout(90000),
    });
    if (!response.ok) {
      return new Response("Report unavailable", { status: response.status === 404 ? 404 : 502 });
    }
    return new Response(response.body, {
      headers: {
        "Content-Type": "text/html; charset=utf-8",
        "Cache-Control": "no-store",
        "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'",
      },
    });
  } catch {
    return new Response("The reports service is unavailable", { status: 502 });
  }
}
