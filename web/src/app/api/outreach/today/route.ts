import { proxy } from "../_proxy";

export async function GET() {
  return proxy("/api/today");
}
