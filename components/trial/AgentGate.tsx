// Z177 · зона Г: экран /try, когда агент не вошёл (или у него нет права) — вместо формы загрузки; только при TRY_LOGIN=1. Разметка и стили — как у основного экрана /try.
import { AGENT_GATE } from "@/components/trial/agent-text";
import l from "@/components/trial/landing.module.css";
import type { TrialLang } from "@/lib/trial/i18n";

export function AgentGate({ lang, kind }: { lang: TrialLang; kind: "login" | "noright" }) {
  const login = kind === "login";
  return (
    <section className={l.one} id="top">
      <div className={l.oneBox} data-testid={login ? "try-login-required" : "try-no-right"}>
        <h1>{(login ? AGENT_GATE.loginTitle : AGENT_GATE.noRightTitle)[lang]}</h1>
        <p className={l.lead}>{(login ? AGENT_GATE.loginText : AGENT_GATE.noRightText)[lang]}</p>
        {login ? (
          <a className={`${l.btn} ${l.btnPrimary} ${l.build}`} href={`/lk/vhod?next=${encodeURIComponent("/try")}`} data-testid="try-login-button">{AGENT_GATE.loginButton[lang]}</a>
        ) : null}
      </div>
    </section>
  );
}
