import type { ReactNode } from "react";
import { requireAdmin } from "@/lib/admin/auth";
import { LkShell } from "@/components/lk/Shell";
import { adminRamka } from "@/lib/admin/ramka";

// Раздел «Админ» — только для владельца (вход формой `/admin/vhod`, `lib/admin/session.ts`); без входа — 404.
// Пункты меню собирает сам каркас по `area` (иконки не передаём с сервера); пункты ЛК партнёра добавятся там же.
export const metadata = { title: "RemLab ЛК · Админ", robots: { index: false, follow: false } };
export const dynamic = "force-dynamic";

export default async function AdminLayout({ children }: { children: ReactNode }) {
  await requireAdmin();
  // пропсы каркаса — одно место (`lib/admin/ramka.ts`), их же берёт рамка страниц /lab (Z177-q24, `components/lab/LabRamka.tsx`)
  return (
    // data-celi44: цели ≥ 44 px на телефоне в общих компонентах (components/base/celi44.ts); `contents` — обёртка не влияет на раскладку.
    <div data-celi44 className="contents">
    <LkShell area="admin" {...adminRamka()}>
      {children}
    </LkShell>
    </div>
  );
}
