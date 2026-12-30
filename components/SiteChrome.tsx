"use client";

// Общая шапка сайта, подвал и плашка cookie не нужны в кабинете (`/lk`, `/admin`): там свой каркас (`components/lk/Shell.tsx`).
// Метка `data-site-chrome` — для рамки, которая зависит не от адреса, а от входа (`/lab/*` внутри Админа, `components/lab/LabRamka.tsx`): она прячет их стилем.
import type { ReactNode } from "react";
import { usePathname } from "next/navigation";

export const hasOwnChrome = (pathname: string): boolean =>
  pathname === "/lk" || pathname.startsWith("/lk/") || pathname === "/admin" || pathname.startsWith("/admin/");

export function SiteChrome({ children }: { children: ReactNode }) {
  return hasOwnChrome(usePathname()) ? null : <div data-site-chrome className="contents">{children}</div>;
}
