"use client";

// Общая шапка сайта, подвал и плашка cookie не нужны в кабинете (`/lk`, `/admin`): там свой каркас (`components/lk/Shell.tsx`).
import type { ReactNode } from "react";
import { usePathname } from "next/navigation";

export const hasOwnChrome = (pathname: string): boolean =>
  pathname === "/lk" || pathname.startsWith("/lk/") || pathname === "/admin" || pathname.startsWith("/admin/");

export function SiteChrome({ children }: { children: ReactNode }) {
  return hasOwnChrome(usePathname()) ? null : <>{children}</>;
}
