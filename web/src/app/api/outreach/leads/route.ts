import { proxy } from "../_proxy";

export async function GET(request: Request) {
  const url = new URL(request.url);
  const sheet = url.searchParams.get("sheet") || "test";
  const campaign = url.searchParams.get("campaign") || "india";
  return proxy(`/api/leads?sheet=${encodeURIComponent(sheet)}&campaign=${encodeURIComponent(campaign)}`);
}
