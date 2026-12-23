import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";
import Script from "next/script";
import { Inter } from "next/font/google";
import "./globals.css";

// Шрифт UUI; self-host на билде (без runtime-запросов к Google — важно для РФ).
// Токен --font-inter читает styles/uui/theme.css (--font-body).
const inter = Inter({ subsets: ["latin", "cyrillic"], variable: "--font-inter" });
import { Providers } from "@/components/Providers";
import { SiteHeader } from "@/components/SiteHeader";
import { SiteChrome } from "@/components/SiteChrome";
import { VersionWatcher } from "@/components/VersionWatcher";
import { MetrikaPageviews } from "@/components/MetrikaPageviews";
import { CookieBanner } from "@/components/legal/CookieBanner";
import { METRIKA_COUNTER_ID, METRIKA_READY_EVENT, metrikaSafeUrl, noMetrikaPath } from "@/lib/metrika";
import { NO_ZOOM_CSS, NO_ZOOM_JS } from "@/lib/page/no-zoom";

// Масштаб страницы на телефоне запрещён (T-20261113-15, владелец TG 1466–1479) — правило `lib/page/no-zoom.ts`; крупный шрифт для
// чтения остаётся своим переключателем (`data-font-scale` ниже).
export const viewport: Viewport = { width: "device-width", initialScale: 1, maximumScale: 1, userScalable: false };

export const metadata: Metadata = {
  title: "remont-lab: ремонт своими руками, смета и материалы",
  description:
    "Помогаем сделать ремонт своими руками хорошо и недорого: калькуляторы материалов, список покупок и смета по ссылке.",
};

// Версия сборки, которой отдана страница (runtime env контейнера). Клиент сравнит её с /api/health
// и предложит обновиться после передеплоя (иначе серверные экшены форм молча ломаются).
const APP_VERSION = process.env.APP_VERSION ?? "dev";

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="ru" className={inter.variable}>
      <head>
        <style dangerouslySetInnerHTML={{ __html: NO_ZOOM_CSS }} />
        <script dangerouslySetInnerHTML={{ __html: NO_ZOOM_JS }} />
        {/* Анти-FOUC масштаба (П4): применяем сохранённый data-font-scale ДО первой отрисовки. */}
        <script
          dangerouslySetInnerHTML={{
            __html: `(function(){try{var s=localStorage.getItem('remlab-font-scale');if(s==='L'||s==='XL'||s==='XXL'){document.documentElement.setAttribute('data-font-scale',s);}}catch(e){}})();`,
          }}
        />
      </head>
      <body>
        <Providers>
        <SiteChrome><SiteHeader /></SiteChrome>
        {children}
        <SiteChrome><footer className="container" style={{ paddingTop: 32, paddingBottom: 24 }}>
          <p className="muted" style={{ fontSize: 12, margin: 0 }}>
            ИП Шубина Юлия Александровна · ОГРНИП 325420500121439 · ИНН 420221376189
          </p>
          <p className="muted" style={{ fontSize: 12, margin: "6px 0 0" }}>
            <a href="/privacy">Политика обработки данных</a> · <a href="/cookies">Cookie</a> · <a href="/terms">Условия</a>
          </p>
        </footer></SiteChrome>
        </Providers>
        <SiteChrome><CookieBanner /></SiteChrome>
        <VersionWatcher current={APP_VERSION} />
        <MetrikaPageviews />
        <Script id="yandex-metrika" strategy="afterInteractive">
          {`
            // Страницы менеджера (/manager), отчёта застройщику (/partner) и пробы агентов (/try) — без Метрики и Вебвизора
            // (планы b2b-02/03, agent-trial-01; lib/metrika.ts:noMetrikaPath).
            // Английский режим (UK) — только после согласия в баннере (b2b-04, components/legal/CookieBanner.tsx).
            // КЛЮЧИ ПОКУПАТЕЛЯ (?s/?c/?coll) в Метрику не уходят (demo-05 п.7, проба tag.js 18.10): defer:true — без
            // автохита, первый хит без ключей шлёт components/MetrikaPageviews.tsx по событию готовности; url/referrer —
            // чистые адреса для служебного запроса счётчика (иначе он берёт location.href); карта кликов и Вебвизор
            // читают location.href сами — на адресе с ключом выключены (карту MetrikaPageviews переключает и на переходах).
            var safeUrl = ${metrikaSafeUrl.toString()};
            var noMetrika = ${noMetrikaPath.toString()};
            window.__remlabMetrika = function () {
              if (window.__remlabMetrikaOn) return; window.__remlabMetrikaOn = true;
              (function(m,e,t,r,i,k,a){
                m[i]=m[i]||function(){(m[i].a=m[i].a||[]).push(arguments)};
                m[i].l=1*new Date();
                for(var j=0;j<document.scripts.length;j++){if(document.scripts[j].src===r){return;}}
                k=e.createElement(t),a=e.getElementsByTagName(t)[0],k.async=1,k.src=r,a.parentNode.insertBefore(k,a)
              })(window,document,'script','https://mc.yandex.ru/metrika/tag.js?id=${METRIKA_COUNTER_ID}','ym');
              var clean = safeUrl(location.href) === location.href;
              if (window.ym) ym(${METRIKA_COUNTER_ID},'init',{ssr:true,defer:true,url:safeUrl(location.href),referrer:safeUrl(document.referrer),webvisor:clean,clickmap:clean,accurateTrackBounce:true,trackLinks:true});
              window.dispatchEvent(new Event('${METRIKA_READY_EVENT}'));
            };
            (function () {
              if (noMetrika(location.pathname)) return;
              var q = new URLSearchParams(location.search).get('lang'), st = null, ok = null;
              try { st = localStorage.getItem('remlab-lang'); ok = localStorage.getItem('remlab-cookies'); } catch (e) {}
              var en = q ? q === 'en' : st === 'en';
              if (!en || ok === 'yes') window.__remlabMetrika();
            })();
          `}
        </Script>
      </body>
    </html>
  );
}
