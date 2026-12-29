import type { Metadata } from "next";
import { AgentGate } from "@/components/trial/AgentGate";
import { LandingHero } from "@/components/trial/LandingHero";
import { TryShell } from "@/components/trial/TryShell";
import { agentActorOfSession, companyStoppedOfSession } from "@/lib/trial/agent-actor";
import { tryLoginOn } from "@/lib/trial/agent-switch";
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
  // Z177 (зона Г): при TRY_LOGIN=1 загрузка — только для вошедшего в кабинет; выключено — экран ровно прежний (тест `try-kak-bylo`)
  const login = tryLoginOn();
  const actor = login ? await agentActorOfSession() : null;
  const stopped = login && !actor && (await companyStoppedOfSession());   // вошёл, компания остановлена — «доступ остановлен», не «войдите» (Z177-n44)
  return (
    <TryShell lang={lang} explicit={explicit} path="/try" fill cabinet signedIn={actor !== null || stopped}>
      {stopped ? <AgentGate lang={lang} kind="stopped" />
        : login && !actor ? <AgentGate lang={lang} kind="login" />
        : login && actor?.role === "accountant" ? <AgentGate lang={lang} kind="noright" />
        : <LandingHero lang={lang} signedIn={login} />}
    </TryShell>
  );
}
