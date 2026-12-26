import type { Metadata } from "next";
import { LandingHero } from "@/components/trial/LandingHero";
import { TryShell } from "@/components/trial/TryShell";
import { textOf } from "@/lib/trial/i18n";
import { pageLang } from "@/lib/trial/page-lang";

// Экран пробы для агентов (план agent-trial-01, T-C): с 16.12.2026 один экран по макету «просто» (владелец TG 5804) —
// загрузка плана, «Построить 3D», пример. Длинный лендинг (как работает, сравнение, пример, образец ожидания, вопросы)
// с страницы убран. Два языка — `?lang=ru|en` (план agent-trial-08, П). Пока не публичный — из поиска закрыт;
// Метрики на /try нет (`lib/metrika.ts:noMetrikaPath`).
type Search = Promise<{ lang?: string | string[] }>;

export async function generateMetadata({ searchParams }: { searchParams: Search }): Promise<Metadata> {
  const { meta } = textOf((await pageLang(await searchParams)).lang);
  return { title: meta.title, description: meta.description, robots: { index: false, follow: false }, referrer: "no-referrer" };
}

export default async function TryPage({ searchParams }: { searchParams: Search }) {
  const { lang, explicit } = await pageLang(await searchParams);
  return (
    <TryShell lang={lang} explicit={explicit} path="/try" fill cabinet>
      <LandingHero lang={lang} />
    </TryShell>
  );
}
