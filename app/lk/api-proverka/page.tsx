import { notFound, redirect } from "next/navigation";
import { ApiProverkaView } from "@/components/lk/ApiProverkaView";
import { LkShell } from "@/components/lk/Shell";
import { isAdminSession } from "@/lib/admin/auth";
import { lkApiProverkaOn } from "@/lib/lk/api-proverka-on";
import { labOpenForAdmin } from "@/lib/lab/otkryt-adminu";
import { proverkaModeOf, proverkaPartners } from "@/lib/lk/api-proverka";
import { partnerSession } from "@/lib/lk/auth";
import { homeOfPartner, homeWithLang, langOfParam, permsOfPartner } from "@/lib/lk/menu-access";

// «Проверка подключения» (Z177-n43, владелец 29.12 07:55) — ТОЛЬКО тест-сайт: без `LK_API_PROVERKA=1` страницы нет (404).
// Администратор компании — от имени своей компании (каркас кабинета); бухгалтер и агент — на свой «дом» (как у «Подключение сайта»).
// Владелец (вход «Админ», партнёрской сессии нет) — каркас «Админ» и выбор компании: «проверять от имени …». Без входа — на вход.
// Страница вне `(kabinet)`: макет кабинета пускает только сотрудника компании, а владельцу нужен свой каркас.

/** `?p=<id>` из каркаса «Админ» — сразу «проверять от имени» этой компании (если она в списке; решает экран). */
const pickOf = (v: string | string[] | undefined): string | undefined => (typeof v === "string" && v.length <= 100 ? v : undefined);

export const metadata = { title: "Проверка подключения · RemLab ЛК" };
export const dynamic = "force-dynamic";

export default async function ApiProverkaPage({ searchParams }: { searchParams: Promise<{ p?: string | string[]; lang?: string | string[] }> }) {
  if (!lkApiProverkaOn()) notFound();
  const appUrl = (process.env.APP_URL ?? "").replace(/\/$/, "");
  const lang = langOfParam((await searchParams)?.lang) ?? "ru";                   // ?lang=en — английские надписи экрана (у владельца и у сотрудника)
  const p = await partnerSession(true);
  if (p) {
    if (p.staffRole !== "admin") redirect(homeWithLang(homeOfPartner(p), (await searchParams)?.lang));
    return (
      <LkShell area="lk" account={{ name: p.name, hint: p.stopped ? "работа остановлена" : "кабинет партнёра", perms: permsOfPartner(p) }} exitAction="/lk/exit" readOnly={p.stopped} apiProverka>
        <ApiProverkaView appUrl={appUrl} company={{ id: p.id, name: p.name, mode: (await proverkaModeOf(p.id)) ?? undefined }} lang={lang} />
      </LkShell>
    );
  }
  if (await isAdminSession()) {
    const companies = await proverkaPartners();
    return (
      <LkShell area="admin" account={{ name: "Владелец", hint: "вход по ключу владельца" }} exitAction="/admin/exit" apiProverka labOpen={labOpenForAdmin()}>
        <ApiProverkaView appUrl={appUrl} companies={companies} pick0={pickOf((await searchParams)?.p)} lang={lang} />
      </LkShell>
    );
  }
  redirect("/lk/vhod");
}
