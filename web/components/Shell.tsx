"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { clearToken } from "@/lib/api";

const LINKS = [
  { href: "/", label: "Dashboard" },
  { href: "/leads", label: "Leads" },
  { href: "/actions", label: "Actions" },
  { href: "/ops", label: "Ops" },
];

export function Shell({
  children,
  authRequired = false,
}: {
  children: React.ReactNode;
  authRequired?: boolean;
}) {
  const pathname = usePathname();
  const router = useRouter();

  function logout() {
    clearToken();
    router.push("/login");
  }

  return (
    <div className="shell">
      <header className="top">
        <div className="brand">
          <strong>Outreach Engine</strong>
          <span>Local ops console</span>
        </div>
        <nav className="nav" aria-label="Primary">
          {LINKS.map((link) => {
            const current =
              link.href === "/"
                ? pathname === "/"
                : pathname === link.href || pathname.startsWith(`${link.href}/`);
            return (
              <Link key={link.href} href={link.href} aria-current={current ? "page" : undefined}>
                {link.label}
              </Link>
            );
          })}
          {authRequired ? (
            <button type="button" className="secondary" onClick={logout}>
              Log out
            </button>
          ) : null}
        </nav>
      </header>
      <main>{children}</main>
    </div>
  );
}
