const BRIDGE = "http://127.0.0.1:8765";

export async function proxy(path: string, init?: RequestInit) {
  const response = await fetch(`${BRIDGE}${path}`, { ...init, cache: "no-store" });
  const text = await response.text();
  return new Response(text, {
    status: response.status,
    headers: { "Content-Type": "application/json" },
  });
}
