"use client";

import { useEffect, useState } from "react";
import { usePathname, useRouter } from "next/navigation";
import { authStatus, getToken } from "@/lib/api";
import { Shell } from "@/components/Shell";

export function AuthGate({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const [ready, setReady] = useState(false);
  const [authRequired, setAuthRequired] = useState(false);
  const isLogin = pathname === "/login";

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const status = await authStatus();
        if (cancelled) return;
        setAuthRequired(status.required);
        if (status.required && !status.authed && !getToken() && !isLogin) {
          router.replace("/login");
          return;
        }
        if (isLogin && (!status.required || status.authed || getToken())) {
          if (!status.required || getToken()) {
            router.replace("/");
            return;
          }
        }
        setReady(true);
      } catch {
        if (!cancelled) setReady(true);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [pathname, router, isLogin]);

  if (!ready) {
    return (
      <div className="shell">
        <p className="muted">Loading…</p>
      </div>
    );
  }

  if (isLogin) return <>{children}</>;
  return <Shell authRequired={authRequired}>{children}</Shell>;
}
