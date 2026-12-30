import type { ReactNode } from "react";

// Кабинет партнёра: закрыт от поисковиков, ответы не кешируются (у каждого партнёра своё).
export const metadata = { title: "RemLab ЛК", robots: { index: false, follow: false } };
export const dynamic = "force-dynamic";

export default function LkRoot({ children }: { children: ReactNode }) {
  // data-celi44: цели ≥ 44 px на телефоне в общих компонентах (components/base/celi44.ts); `contents` — обёртка не влияет на раскладку.
  return <div data-celi44 className="contents">{children}</div>;
}
