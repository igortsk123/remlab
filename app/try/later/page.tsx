import type { Metadata } from "next";
import { buyerLaterView } from "@/contracts/partner-api";
import { PausedNotice } from "@/components/trial/PausedNotice";
import { TryShell } from "@/components/trial/TryShell";
import { buyerNameOf } from "@/lib/partner-api/buyer-name";
import { pageLang } from "@/lib/trial/page-lang";

// Покупатель партнёра, когда сайту сейчас не принимают новые планировки (кадр 4в макета ЛК, указания d1): спокойное «сейчас недоступно» без слов про лимит,
// пакет и оплату. Адрес — «потом», а не «лимит»: покупатель видит его в строке браузера. `?p=<id партнёра>` — чтобы назвать сайт по имени; без него или с чужим
// id — вид «без имени». Из поиска закрыт, без referrer (как весь /try). Готовые туры (`/try/<id>`) это не затрагивает: лимит закрывает только новые планировки.
type Search = Promise<{ lang?: string | string[]; p?: string | string[] }>;

export async function generateMetadata({ searchParams }: { searchParams: Search }): Promise<Metadata> {
  const sp = await searchParams;
  const { lang } = await pageLang(sp);
  return { title: buyerLaterView(lang, await buyerNameOf(sp.p)).tab, robots: { index: false, follow: false }, referrer: "no-referrer" };
}

export default async function LaterPage({ searchParams }: { searchParams: Search }) {
  const sp = await searchParams;
  const { lang, explicit } = await pageLang(sp);
  const view = buyerLaterView(lang, await buyerNameOf(sp.p));
  return (
    <TryShell lang={lang} explicit={explicit} path="/try/later" fill>
      <PausedNotice view={view} />
    </TryShell>
  );
}
