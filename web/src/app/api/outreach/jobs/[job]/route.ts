import { proxy } from "../../_proxy";

const ALLOWED = new Set(["verify", "assemble", "find", "review", "sync"]);

export async function POST(request: Request, context: { params: Promise<{ job: string }> }) {
  const { job } = await context.params;
  if (!ALLOWED.has(job)) {
    return Response.json({ error: "Unknown job" }, { status: 404 });
  }
  const body = await request.text();
  return proxy(`/api/jobs/${job}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body,
  });
}
