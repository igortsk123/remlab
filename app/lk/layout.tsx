import type { ReactNode } from "react";

// Кабинет партнёра: закрыт от поисковиков, ответы не кешируются (у каждого партнёра своё).
export const metadata = { title: "RemLab ЛК", robots: { index: false, follow: false } };
export const dynamic = "force-dynamic";

export default function LkRoot({ children }: { children: ReactNode }) {
  return children;
}
