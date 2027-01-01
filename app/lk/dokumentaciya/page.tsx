import { redirect } from "next/navigation";
import { ApiDocs, PUBLIC_DOCS_HREF } from "@/components/partner-docs/ApiDocs";
import { LkShell } from "@/components/lk/Shell";
import { partnerSession } from "@/lib/lk/auth";
import { lkKeys } from "@/lib/lk/keys";
import { homeOfPartner, homeWithLang, permsOfPartner } from "@/lib/lk/menu-access";
import { primeryVhod } from "@/lib/lk/primery-vhod";

export const metadata = { title: "Инструкция для программиста · RemLab ЛК" };

// «Инструкция для программиста» в кабинете (Z119, владелец TG 5188): пункт меню ЛК. Не вошёл — на открытую страницу `/partner/api`
// (тот же текст без меню кабинета): ссылку из письма или чата открывает и программист партнёра без входа. Поэтому страница
// не в группе `(kabinet)`: её каркас отправил бы на вход.
export default async function LkApiDocsPage({ searchParams }: { searchParams: Promise<{ lang?: string | string[] }> }) {
  const partner = await partnerSession();
  if (!partner) redirect(PUBLIC_DOCS_HREF);
  const perms = permsOfPartner(partner);
  if (!perms.includes("docs.view")) redirect(homeWithLang(homeOfPartner(partner), (await searchParams)?.lang));   // агенту без API документация не нужна
  // «Примеры кода» (Z177-n55): ключи видит и создаёт администратор компании (`keys.company`); у остальных метка «ВАШ_КЛЮЧ» и без кнопки создания.
  // Решение по плашке ключа — чистой функцией (lib/lk/primery-vhod.ts, Z4240): список ключей — настоящий из базы, без права его даже не спрашиваем.
  const keys = perms.includes("keys.company") ? await lkKeys(partner.id) : null;
  const primery = primeryVhod(perms, keys);
  return (
    <LkShell area="lk" account={{ name: partner.name, hint: "кабинет партнёра", perms }} exitAction="/lk/exit">
      <ApiDocs share primery={primery} />
    </LkShell>
  );
}
