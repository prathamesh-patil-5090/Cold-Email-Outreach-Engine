import { proxy } from "../../_proxy";

export async function POST(request: Request) {
  const body = await request.text();
  return proxy("/api/leads/status", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body,
  });
}
