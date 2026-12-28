import { redirect } from "next/navigation";
import { ApiDocs, PUBLIC_DOCS_HREF } from "@/components/partner-docs/ApiDocs";
import { LkShell } from "@/components/lk/Shell";
import { partnerSession } from "@/lib/lk/auth";

export const metadata = { title: "Документация API · RemLab ЛК" };

// «Документация API» в кабинете (Z119, владелец TG 5188): пункт меню ЛК. Не вошёл — на открытую страницу `/partner/api`
// (тот же текст без меню кабинета): ссылку из письма или чата открывает и программист партнёра без входа. Поэтому страница
// не в группе `(kabinet)`: её каркас отправил бы на вход.
export default async function LkApiDocsPage() {
  const partner = await partnerSession();
  if (!partner) redirect(PUBLIC_DOCS_HREF);
  return (
    <LkShell area="lk" account={{ name: partner.name, hint: "кабинет партнёра", role: partner.role }} exitAction="/lk/exit">
      <ApiDocs share />
    </LkShell>
  );
}
