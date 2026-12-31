import { AGENT_GATE } from "@/components/trial/agent-text";
import l from "@/components/trial/landing.module.css";
import { withLang, type TrialLang } from "@/lib/trial/i18n";

const VID = {
  login: { id: "try-login-required", title: AGENT_GATE.loginTitle, text: AGENT_GATE.loginText },
  noright: { id: "try-no-right", title: AGENT_GATE.noRightTitle, text: AGENT_GATE.noRightText },
  stopped: { id: "try-company-stopped", title: AGENT_GATE.stoppedTitle, text: AGENT_GATE.stoppedText },
} as const;

export function AgentGate({ lang, kind }: { lang: TrialLang; kind: keyof typeof VID | "limit-admin" | "limit-other" }) {
  if (kind === "limit-admin" || kind === "limit-other") {
    const admin = kind === "limit-admin";
    return (
      <section className={l.one} id="top">
        <div className={l.oneBox} data-testid="try-limit">
          <h1>{AGENT_GATE.limitTitle[lang]}</h1>
          <p className={l.lead}>{(admin ? AGENT_GATE.limitAdminText : AGENT_GATE.limitOtherText)[lang]}</p>
          {admin ? <a className={`${l.btn} ${l.btnPrimary} ${l.build}`} href="/lk/limit" data-testid="try-limit-button">{AGENT_GATE.limitButton[lang]}</a> : null}
        </div>
      </section>
    );
  }
  const login = kind === "login";
  const v = VID[kind];
  return (
    <section className={l.one} id="top">
      <div className={l.oneBox} data-testid={v.id}>
        <h1>{v.title[lang]}</h1>
        <p className={l.lead}>{v.text[lang]}</p>
        {login ? (
          <a className={`${l.btn} ${l.btnPrimary} ${l.build}`} href={`/lk/vhod?next=${encodeURIComponent(withLang("/try", lang))}`} data-testid="try-login-button">{AGENT_GATE.loginButton[lang]}</a>
        ) : null}
      </div>
    </section>
  );
}
