import { proxy } from "../_proxy";

export async function POST(request: Request) {
  return proxy("/api/schedule", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: await request.text(),
  });
}
