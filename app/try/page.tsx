import type { Metadata } from "next";
import { AgentGate } from "@/components/trial/AgentGate";
import { LandingHero } from "@/components/trial/LandingHero";
import { TryShell } from "@/components/trial/TryShell";
import { agentActorOfSession, companyStoppedOfSession } from "@/lib/trial/agent-actor";
import { companyRemaining } from "@/lib/trial/agent-limit";
import { tryScreen } from "@/lib/trial/agent-screen";
import { tryLoginOn } from "@/lib/trial/agent-switch";
import { textOf } from "@/lib/trial/i18n";
import { pageLang } from "@/lib/trial/page-lang";

type Search = Promise<{ lang?: string | string[] }>;

export async function generateMetadata({ searchParams }: { searchParams: Search }): Promise<Metadata> {
  const { meta } = textOf((await pageLang(await searchParams)).lang);
  return { title: meta.title, description: meta.description, robots: { index: false, follow: false }, referrer: "no-referrer" };
}

export default async function TryPage({ searchParams }: { searchParams: Search }) {
  const { lang, explicit } = await pageLang(await searchParams);
  const login = tryLoginOn();
  const actor = login ? await agentActorOfSession() : null;
  const stopped = login && !actor && (await companyStoppedOfSession());
  const first = tryScreen(login, actor, null);                                                       // Z456: «нет права» (бухгалтер, агент без «/try») решается без остатка
  const screen = first === "form" && actor ? tryScreen(login, actor, await companyRemaining(actor.partnerId)) : first;   // K02: остаток 0 — форма недоступна, сказано что делать
  return (
    <TryShell lang={lang} explicit={explicit} path="/try" fill cabinet signedIn={actor !== null || stopped}>
      {stopped ? <AgentGate lang={lang} kind="stopped" />
        : login && !actor ? <AgentGate lang={lang} kind="login" />
        : screen === "noright" ? <AgentGate lang={lang} kind="noright" />
        : screen === "limit-admin" || screen === "limit-other" ? <AgentGate lang={lang} kind={screen} />
        : <LandingHero lang={lang} signedIn={login} />}
    </TryShell>
  );
}
