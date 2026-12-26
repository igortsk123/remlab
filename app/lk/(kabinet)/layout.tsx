import type { ReactNode } from "react";
import { LkShell } from "@/components/lk/Shell";
import { requirePartner } from "@/lib/lk/auth";

// Все страницы кабинета: не вошёл — на вход. Меню и «Выйти» — общий каркас (`Shell.tsx`), в карточке аккаунта — название партнёра.
export default async function KabinetLayout({ children }: { children: ReactNode }) {
  const partner = await requirePartner();
  return (
    <LkShell area="lk" account={{ name: partner.name, hint: "кабинет партнёра", role: partner.role }} exitAction="/lk/exit">
      {children}
    </LkShell>
  );
}
