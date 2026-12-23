import type { ReactNode } from "react";
import { requireAdmin } from "@/lib/admin/auth";
import { LkShell } from "@/components/lk/Shell";
import { ADMIN_ITEMS } from "@/components/lk/menu";

// Раздел «Админ» — только для владельца (вход по ссылке с ключом, `lib/admin/session.ts`); без входа — 404.
// Пункты ЛК партнёра (Задания, Ключи API, Лимит, Отчёт) добавятся в это меню, когда у них появятся страницы.
export const metadata = { title: "RemLab ЛК · Админ", robots: { index: false, follow: false } };
export const dynamic = "force-dynamic";

export default async function AdminLayout({ children }: { children: ReactNode }) {
  await requireAdmin();
  return (
    <LkShell
      sections={[{ title: "Админ", items: ADMIN_ITEMS }]}
      account={{ name: "Владелец", hint: "вход по ключу владельца" }}
      exitAction="/admin/exit"
    >
      {children}
    </LkShell>
  );
}
