import { notFound, redirect } from "next/navigation";
import { ApiProverkaView } from "@/components/lk/ApiProverkaView";
import { LkShell } from "@/components/lk/Shell";
import { isAdminSession } from "@/lib/admin/auth";
import { lkApiProverkaOn } from "@/lib/lk/api-proverka-on";
import { proverkaPartners } from "@/lib/lk/api-proverka";
import { partnerSession } from "@/lib/lk/auth";
import { homeOfPartner, permsOfPartner } from "@/lib/lk/menu-access";

// «Проверка API» (Z177-n43, владелец 29.12 07:55) — ТОЛЬКО тест-сайт: без `LK_API_PROVERKA=1` страницы нет (404).
// Администратор компании — от имени своей компании (каркас кабинета); бухгалтер и агент — на свой «дом» (как у «Ключи и секрет»).
// Владелец (вход «Админ», партнёрской сессии нет) — каркас «Админ» и выбор компании: «проверять от имени …». Без входа — на вход.
// Страница вне `(kabinet)`: макет кабинета пускает только сотрудника компании, а владельцу нужен свой каркас.

export const metadata = { title: "Проверка API · RemLab ЛК" };
export const dynamic = "force-dynamic";

export default async function ApiProverkaPage() {
  if (!lkApiProverkaOn()) notFound();
  const appUrl = (process.env.APP_URL ?? "").replace(/\/$/, "");
  const p = await partnerSession(true);
  if (p) {
    if (p.staffRole !== "admin") redirect(homeOfPartner(p));
    return (
      <LkShell area="lk" account={{ name: p.name, hint: p.stopped ? "работа остановлена" : "кабинет партнёра", perms: permsOfPartner(p) }} exitAction="/lk/exit" readOnly={p.stopped} apiProverka>
        <ApiProverkaView appUrl={appUrl} company={{ id: p.id, name: p.name }} />
      </LkShell>
    );
  }
  if (await isAdminSession()) {
    const companies = await proverkaPartners();
    return (
      <LkShell area="admin" account={{ name: "Владелец", hint: "вход по ключу владельца" }} exitAction="/admin/exit" apiProverka>
        <ApiProverkaView appUrl={appUrl} companies={companies} />
      </LkShell>
    );
  }
  redirect("/lk/vhod");
}
