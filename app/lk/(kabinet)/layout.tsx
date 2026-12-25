import type { ReactNode } from "react";
import { LkShell } from "@/components/lk/Shell";
import { requirePartner } from "@/lib/lk/auth";

// Все страницы кабинета: не вошёл — на вход. Меню и «Выйти» — общий каркас (`Shell.tsx`), в карточке аккаунта — название партнёра.
export default async function KabinetLayout({ children }: { children: ReactNode }) {
  const partner = await requirePartner(true);   // остановленный входит: ему открыто только чтение готового (Z134)
  return (
    <LkShell area="lk" account={{ name: partner.name, hint: partner.stopped ? "работа остановлена" : "кабинет партнёра", role: partner.role }} exitAction="/lk/exit" readOnly={partner.stopped}>
      {partner.stopped && (
        <p role="note" className="note mb-6">
          Работа с вами остановлена. Готовые планировки можно смотреть и скачивать до конца срока хранения; новые планировки не принимаются, пополнить пакет и продлить тур нельзя.
        </p>
      )}
      {children}
    </LkShell>
  );
}
