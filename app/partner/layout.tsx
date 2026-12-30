import type { ReactNode } from "react";
import { PODVAL44_CSS } from "@/lib/page/podval44";

// Раздел `/partner/*` (Документация API, отчёт): ссылки сквозного подвала ≥44 px на телефоне — `lib/page/podval44.ts`
// (Z177-n56о, вариант B). В кабинете (/lk, /admin) сквозного подвала нет (SiteChrome). Тот же приём, что у `/try`
// (TryShell: стиль страницы над сквозным каркасом).
export default function PartnerLayout({ children }: { children: ReactNode }) {
  return (
    <>
      <style>{PODVAL44_CSS}</style>
      {children}
    </>
  );
}
