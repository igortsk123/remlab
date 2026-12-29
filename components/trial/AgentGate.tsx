// Z177 · зона Г: экран /try, когда агент не вошёл (или у него нет права, или компания остановлена — Z177-n44) — вместо формы загрузки; только при TRY_LOGIN=1. Разметка и стили — как у основного экрана /try.
import { AGENT_GATE } from "@/components/trial/agent-text";
import l from "@/components/trial/landing.module.css";
import type { TrialLang } from "@/lib/trial/i18n";

const VID = {
  login: { id: "try-login-required", title: AGENT_GATE.loginTitle, text: AGENT_GATE.loginText },
  noright: { id: "try-no-right", title: AGENT_GATE.noRightTitle, text: AGENT_GATE.noRightText },
  stopped: { id: "try-company-stopped", title: AGENT_GATE.stoppedTitle, text: AGENT_GATE.stoppedText },
} as const;

export function AgentGate({ lang, kind }: { lang: TrialLang; kind: keyof typeof VID }) {
  const login = kind === "login";
  const v = VID[kind];
  return (
    <section className={l.one} id="top">
      <div className={l.oneBox} data-testid={v.id}>
        <h1>{v.title[lang]}</h1>
        <p className={l.lead}>{v.text[lang]}</p>
        {login ? (
          <a className={`${l.btn} ${l.btnPrimary} ${l.build}`} href={`/lk/vhod?next=${encodeURIComponent("/try")}`} data-testid="try-login-button">{AGENT_GATE.loginButton[lang]}</a>
        ) : null}
      </div>
    </section>
  );
}
