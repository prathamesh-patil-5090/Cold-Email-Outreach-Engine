import { proxy } from "../_proxy";

export async function POST(request: Request) {
  const body = (await request.json()) as { dry_run?: boolean };
  const payload = { ...body, dry_run: body.dry_run === false ? false : true };
  return proxy("/api/send", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}
