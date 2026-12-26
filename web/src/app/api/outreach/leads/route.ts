import { proxy } from "../_proxy";

export async function GET(request: Request) {
  const url = new URL(request.url);
  const sheet = url.searchParams.get("sheet") || "test";
  return proxy(`/api/leads?sheet=${encodeURIComponent(sheet)}`);
}
