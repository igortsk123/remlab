import type { Metadata } from "next";
import { PausedNotice } from "@/components/trial/PausedNotice";
import { TryShell } from "@/components/trial/TryShell";
import { textOf } from "@/lib/trial/i18n";
import { pageLang } from "@/lib/trial/page-lang";

// Покупатель партнёра, когда сайту сейчас не принимают новые планировки (кадр 4в макета ЛК): сообщение без слов про пакет, лимит и партнёра.
// Адрес — «потом», а не «лимит»: покупатель видит его в строке браузера. Из поиска закрыт, без referrer (как весь /try).
type Search = Promise<{ lang?: string | string[] }>;

export async function generateMetadata({ searchParams }: { searchParams: Search }): Promise<Metadata> {
  const { meta } = textOf((await pageLang(await searchParams)).lang);
  return { title: meta.pausedTitle, robots: { index: false, follow: false }, referrer: "no-referrer" };
}

export default async function LaterPage({ searchParams }: { searchParams: Search }) {
  const { lang, explicit } = await pageLang(await searchParams);
  return (
    <TryShell lang={lang} explicit={explicit} path="/try/later" fill>
      <PausedNotice lang={lang} />
    </TryShell>
  );
}
