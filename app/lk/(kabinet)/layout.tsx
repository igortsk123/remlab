import type { ReactNode } from "react";
import { LkShell } from "@/components/lk/Shell";
import { lkApiProverkaOn } from "@/lib/lk/api-proverka-on";
import { requirePartner } from "@/lib/lk/auth";
import { permsOfPartner } from "@/lib/lk/menu-access";

// Все страницы кабинета: не вошёл — на вход. Меню и «Выйти» — общий каркас (`Shell.tsx`), в карточке аккаунта — название партнёра.
export default async function KabinetLayout({ children }: { children: ReactNode }) {
  const partner = await requirePartner(true);   // остановленный входит: ему открыто только чтение готового (Z134)
  return (
    <LkShell area="lk" account={{ name: partner.name, hint: partner.stopped ? "работа остановлена" : "кабинет партнёра", perms: permsOfPartner(partner) }} exitAction="/lk/exit" readOnly={partner.stopped} apiProverka={lkApiProverkaOn()}>
      {partner.stopped && (
        <p role="note" className="note mb-6">
          Работа с вами остановлена. Готовые планировки можно смотреть и скачивать до конца срока хранения; новые планировки не принимаются, пополнить пакет и продлить тур нельзя.
        </p>
      )}
      {children}
    </LkShell>
  );
}
