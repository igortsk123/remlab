// Оболочка страниц пробы `/try*` (план agent-trial-01, T-C; два языка — agent-trial-08, П): шапка и подвал лендинга
// (макет v3-en-final, TG 420) вместо сквозных русских (`components/SiteHeader.tsx`, подвал `app/layout.tsx`) — их скрываем
// стилем страницы, как `app/flat/page.tsx`. Язык держится в `?lang=`. Переключатель «Русский · English» — в шапке справа
// (макет «просто», владелец TG 5804, 16.12.2026; до того был в подвале, как у `/demo`). `fill` — экран одной страницей по центру (`/try`).

import Link from "next/link";
import type { ReactNode } from "react";
import { HtmlLang } from "@/components/trial/HtmlLang";
import { LangSwitch } from "@/components/trial/LangSwitch";
import l from "@/components/trial/landing.module.css";
import { LANG_KEY, textOf, withLang, type TrialLang } from "@/lib/trial/i18n";

const HIDE_SITE_CHROME = ".site-header{display:none}:root{--site-header-h:0px}body footer.container{display:none}";

// Язык не задан в адресе — сервер выбрал по браузеру; сохранённый выбор человека (как в `/demo`) главнее: до показа
// страницы перезагружаем её с `?lang=`. Адрес с `?lang=` скрипта не получает.
const savedLangJs = (current: TrialLang) =>
  `(function(){try{var s=localStorage.getItem(${JSON.stringify(LANG_KEY)});if((s==="ru"||s==="en")&&s!==${JSON.stringify(current)}){` +
  `var u=new URL(location.href);u.searchParams.set("lang",s);location.replace(u.toString());}}catch(e){}})();`;

type Props = { lang: TrialLang; explicit: boolean; path: string; children: ReactNode; fill?: boolean; cabinet?: boolean; signedIn?: boolean };

export function TryShell({ lang, explicit, path, children, fill, cabinet, signedIn }: Props) {
  const t = textOf(lang).shell;
  const home = withLang("/try", lang);
  return (
    <div lang={textOf(lang).htmlLang} className={l.root}>
      <HtmlLang lang={lang} />
      {explicit ? null : <script dangerouslySetInnerHTML={{ __html: savedLangJs(lang) }} />}
      <style>{HIDE_SITE_CHROME}</style>
      <header className={l.header}>
        <div className={l.wrap}>
          <Link className={l.logo} href={home}><i>R</i>RemLab</Link>
          <div className={l.headRight}>
            {/* Партнёрам: вход в кабинет. Шапку сайта на /try прячет HIDE_SITE_CHROME, поэтому кнопка — здесь (владелец, TG 5225 п. 7 и 5762); только на самой /try, не на страницах покупателей */}
            {cabinet && signedIn ? <Link className={`${l.btn} ${l.btnPrimary} ${l.cabinet}`} href="/lk/zadaniya" data-testid="trial-cabinet-in">{t.cabinetIn}</Link> : null}
            {cabinet && !signedIn ? <Link className={`${l.btn} ${l.btnPrimary} ${l.cabinet}`} href="/lk/vhod" data-testid="trial-cabinet">{t.cabinet}</Link> : null}
            <LangSwitch lang={lang} path={path} label={t.langLabel} />
          </div>
        </div>
      </header>
      <main className={fill ? l.mainFill : undefined}>{children}</main>
      <footer className={l.footer}>
        <div className={l.wrap}>
          <span>{t.beta}</span>
          {/* Контактного адреса в проекте нет (`lib/legal/texts.ts` — {{privacy e-mail}}): «Contact» ведёт на «Who we are». */}
          <span><Link href={`/privacy?lang=${lang}`}>{t.privacy}</Link> · <Link href={`/privacy?lang=${lang}`}>{t.contact}</Link></span>
        </div>
      </footer>
    </div>
  );
}
