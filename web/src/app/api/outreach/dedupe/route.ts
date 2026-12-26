import { proxy } from "../_proxy";

export async function GET(request: Request) {
  const url = new URL(request.url);
  return proxy(`/api/dedupe?${url.searchParams.toString()}`);
}
