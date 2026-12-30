// Каркас экрана «Проверка API» (Z177-q15, шаг У1): шапка, карточка запроса и ответ под ней. Вынесено из `ApiProverkaView.tsx` без смены вида и текстов; надписи — из словаря консоли (`lib/lk/api-proverka-teksty.ts`, r17), русский по умолчанию.

import type { ReactNode } from "react";
import { tekst, type Yazyk } from "@/lib/lk/api-proverka-teksty";

export type Raw = { status: number; body: unknown };
export type Answer = { text: string; bad?: boolean; raw: Raw };

/** Шапка: заголовок, подпись и метка «Тест-сайт» (тексты — `api-konsol-teksty.md` § 1). */
export function Shapka({ mode, companyName, lang = "ru" }: { mode?: "test" | "live"; companyName?: string; lang?: Yazyk }) {
  return (
    <div>
      <div role="heading" aria-level={1} className="text-display-xs font-semibold text-primary">{tekst("screen.title", lang)}</div>
      <p className="mt-2 text-md text-tertiary">{tekst("screen.lead", lang)}</p>
      <p className="mt-2 text-sm font-medium text-secondary" data-testid="proverka-sreda">{tekst("screen.env", lang)}</p>
      {mode === "test" && <p className="mt-1 text-sm font-medium text-success-primary" data-testid="proverka-rezhim">{tekst("env.test", lang)}</p>}
      {mode === "live" && <p className="mt-1 text-sm font-medium text-error-primary" data-testid="proverka-rezhim">{companyName ? tekst("env.live", lang, { name: companyName }) : tekst("screen.env.live", lang)}</p>}
    </div>
  );
}

/** Карточка запроса. `spisyvaet`: false — «Не спишет», true — «Спишет 1 планировку» (до нажатия, ТЗ § 4.3); не задано — без метки. */
export function ZaprosKarta({ title, spisyvaet, children, lang = "ru" }: { title: string; spisyvaet?: boolean; children: ReactNode; lang?: Yazyk }) {
  return (
    <section className="flex flex-col gap-3 rounded-xl border border-secondary bg-primary p-4 sm:p-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div role="heading" aria-level={2} className="text-lg font-semibold text-primary">{title}</div>
        {spisyvaet !== undefined && (
          <span data-testid="proverka-metka" className={`rounded-full border border-secondary px-2.5 py-0.5 text-xs font-medium ${spisyvaet ? "text-warning-primary" : "text-success-primary"}`}>
            {tekst(spisyvaet ? "badge.charges" : "badge.free", lang)}
          </span>
        )}
      </div>
      {children}
    </section>
  );
}

export function Otvet({ a, lang = "ru" }: { a: Answer | null; lang?: Yazyk }) {
  if (!a) return null;
  return (
    <div className="flex flex-col gap-2" data-testid="proverka-otvet">
      <p role={a.bad ? "alert" : "status"} className={a.bad ? "text-lg font-semibold text-error-primary" : "text-lg font-semibold text-primary"}>{a.text}</p>
      <details className="text-sm text-tertiary">
        <summary className="cursor-pointer select-none">{tekst("screen.raw.show", lang)}</summary>
        <pre className="mt-2 max-w-full overflow-x-auto whitespace-pre-wrap break-all rounded-lg bg-secondary p-3 text-xs text-secondary">{`HTTP ${a.raw.status}\n${JSON.stringify(a.raw.body, null, 2)}`}</pre>
      </details>
    </div>
  );
}
