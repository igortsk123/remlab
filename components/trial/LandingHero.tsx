// Экран `/try` целиком (упрощён по макету «просто», владелец TG 5804, 16.12.2026): заголовок, одна фраза, загрузка плана,
// кнопка «Построить 3D», ссылка на пример и свёрнутое «Как это работает». Всё остальное с лендинга убрано.
// Тексты на двух языках — `landing-text.ts`; пример — готовый тур `/demo/` (без опроса стиля, `quiz=0`).
// Не `/test/…`: на новом проде `/test/*` закрыт (`caddy/Caddyfile.rem-lab`, Д2), страница показа там даёт 404; путь сверяет `tests/unit/try-primer-ssylka.test.ts`.

import { landingText } from "@/components/trial/landing-text";
import { UploadForm } from "@/components/trial/UploadForm";
import l from "@/components/trial/landing.module.css";
import type { TrialLang } from "@/lib/trial/i18n";

export function LandingHero({ lang, signedIn = false }: { lang: TrialLang; signedIn?: boolean }) {
  const t = landingText(lang).hero;
  return (
    <section className={l.one} id="top">
      <div className={l.oneBox}>
        <h1>{t.h1}</h1>
        <p className={l.lead}>{t.lead}</p>
        <UploadForm lang={lang} signedIn={signedIn} />
        <a className={l.exLink} href={`/demo/?lang=${lang}&quiz=0`} data-testid="try-example">{t.example}</a>
        <details className={l.how1} data-testid="try-how">
          <summary><b>{t.howTitle}</b> <span>{t.howLine}</span></summary>
          <ol>{t.howSteps.map(([b, s]) => <li key={b}><b>{b}</b> <span>{s}</span></li>)}</ol>
        </details>
      </div>
    </section>
  );
}
