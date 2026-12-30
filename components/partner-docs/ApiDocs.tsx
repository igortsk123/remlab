// «Инструкция для программиста» для партнёров (Z119, владелец TG 5188): инструкция `docs/partner-api-v1/README.md` страницей в стиле Untitled UI (как ЛК).
// Один источник: текст — сама инструкция (тест `partner-api-doc` сверяет её с кодом API), здесь только вид. Разделы «## …» — карточки,
// оглавление — справа на ПК и раскрывающимся списком на телефоне; таблицы на телефоне — карточками, у кода — «Копировать».
// Два входа: `/partner/api` — открыто без входа (тот же адрес пропускает Caddyfile.rem-lab, `@partnerdocs`); `/lk/dokumentaciya` — пункт
// «Инструкция для программиста» в кабинете партнёра (`share`: ссылка без входа для программиста).

import { Fragment, type ReactNode } from "react";
import { CopyCode } from "@/components/partner-docs/CopyCode";
import { PrimeryKoda, type PrimeryKodaProps } from "@/components/partner-docs/PrimeryKoda";
import { SITE_HOST } from "@/lib/partner-api/adres";
import { parse, toc, type Block, type Inline } from "@/lib/partner-api/doc-md";
import { PARTNER_API_DOC_MD } from "@/lib/partner-api/doc-files";

/** Открытая страница (без входа) и скачивание примера — адреса, которые новый прод пропускает (`@partnerdocs`, черновик рабочего 1 280bc4314). */
export const PUBLIC_DOCS_HREF = "/partner/api";
export const PRIMER_HREF = "/partner/api/primer.mjs";
/** Страница в кабинете (пункт меню «Инструкция для программиста»). */
export const LK_DOCS_HREF = "/lk/dokumentaciya";

/** Ссылка из инструкции → адрес на сайте: пример программы — скачивание, внешние — как есть, якоря — как есть. */
export const hrefOf = (href: string): string => (href === "primer.mjs" ? PRIMER_HREF : href);

function Text({ inl }: { inl: Inline[] }) {
  return (
    <>
      {inl.map((x, i) => {
        if (x.t === "code")
          return (
            <code key={i} className="rounded-md bg-secondary px-1.5 py-0.5 font-mono text-[13px] text-primary ring-1 ring-secondary ring-inset">
              {x.v}
            </code>
          );
        if (x.t === "b")
          return (
            <b key={i} className="font-semibold text-primary">
              {x.v}
            </b>
          );
        if (x.t === "a") {
          const href = hrefOf(x.href);
          const out = /^https?:/.test(href);
          return (
            <a key={i} href={href} {...(out ? { target: "_blank", rel: "noopener noreferrer" } : {})} className="py-3.5 font-semibold text-brand-secondary underline-offset-2 hover:underline md:py-0">
              {x.v}
            </a>
          );
        }
        return <span key={i}>{x.v}</span>;
      })}
    </>
  );
}

function Table({ b }: { b: Extract<Block, { t: "table" }> }) {
  return (
    <>
    {/* телефон: строка таблицы — карточка «первая ячейка — заголовок, остальные — подпись столбца и значение» */}
    <div className="flex flex-col divide-y divide-secondary rounded-lg border border-secondary md:hidden">
      {b.rows.map((r, i) => (
        <div key={i} className="flex flex-col gap-2 px-4 py-3 text-sm">
          <div className="font-semibold text-primary">
            <Text inl={r[0] ?? []} />
          </div>
          {r.slice(1).map((c, j) => (
            <div key={j} className="flex flex-col gap-0.5">
              <span className="text-xs font-medium text-tertiary">
                <Text inl={b.head[j + 1] ?? []} />
              </span>
              <span className="text-secondary">
                <Text inl={c} />
              </span>
            </div>
          ))}
        </div>
      ))}
    </div>
    <div className="hidden overflow-x-auto rounded-lg border border-secondary md:block">
      <table className="w-full border-collapse text-left text-sm">
        <thead className="bg-secondary">
          <tr>
            {b.head.map((c, i) => (
              <th key={i} scope="col" className="h-9 border-b border-secondary px-4 text-xs font-medium whitespace-nowrap text-tertiary">
                <Text inl={c} />
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {b.rows.map((r, i) => (
            <tr key={i} className="border-b border-secondary last:border-b-0">
              {r.map((c, j) => (
                <td key={j} className="px-4 py-3 align-top text-secondary">
                  <Text inl={c} />
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
    </>
  );
}

function BlockView({ b }: { b: Block }) {
  switch (b.t) {
    case "h":
      return b.level === 3 ? (
        <div role="heading" aria-level={3} className="pt-1 text-md font-semibold text-primary">
          {b.text}
        </div>
      ) : null;
    case "p":
      // div, не p: у p и h1–h3 общие стили сайта вне слоёв (globals.css) перебивают отступы и размеры ЛК — как в LimitView
      return (
        <div className="text-sm leading-6 text-secondary">
          <Text inl={b.inl} />
        </div>
      );
    case "ul":
    case "ol": {
      const L = b.t === "ul" ? "ul" : "ol";
      return (
        <L className={`flex flex-col gap-2 pl-5 text-sm leading-6 text-secondary ${b.t === "ul" ? "list-disc" : "list-decimal"} marker:text-quaternary`}>
          {b.items.map((it, i) => (
            <li key={i}>
              <Text inl={it} />
            </li>
          ))}
        </L>
      );
    }
    case "table":
      return <Table b={b} />;
    case "code":
      return <CopyCode text={b.text} label={b.lang === "json" ? "Ответ" : b.lang === "js" ? "Node.js" : "Команда"} />;
  }
}

type Section = { id: string; title: string | null; blocks: Block[] };

/** Блоки → разделы по «## »; заголовок «# » не показываем (у страницы свой), текст до первого «## » — вводный раздел без заголовка. */
export function sections(blocks: Block[]): Section[] {
  const out: Section[] = [{ id: "vvedenie", title: null, blocks: [] }];
  for (const b of blocks) {
    if (b.t === "h" && b.level === 1) continue;
    if (b.t === "h" && b.level === 2) out.push({ id: b.id, title: b.text, blocks: [] });
    else out[out.length - 1]!.blocks.push(b);
  }
  return out.filter((s) => s.title || s.blocks.length);
}

function Toc({ items }: { items: { id: string; text: string }[] }) {
  return (
    <div className="flex flex-col gap-0.5">
      {items.map((t) => (
        <a key={t.id} href={`#${t.id}`} className="flex min-h-11 items-center rounded-md px-3 text-sm font-medium text-tertiary hover:bg-secondary_hover hover:text-primary lg:min-h-9">
          {tocLabel(t.text)}
        </a>
      ))}
    </div>
  );
}

const Heading = ({ children }: { children: ReactNode }) => (
  <div role="heading" aria-level={2} className="text-lg font-semibold text-primary">
    {children}
  </div>
);

/** В оглавлении: название раздела без адреса запроса, «Статус планировки (`GET /plans/{id}`)» → «Статус планировки». */
export const tocLabel = (text: string): string => text.split(/ \(`/)[0]!.replace(/`/g, "");

/** «Примеры кода» (Z177-n55): карточка стоит сразу после «Быстрого старта» и есть в оглавлении под тем же номером. */
export const PRIMERY_ID = "primery-koda";
const AFTER_SECTION = "Быстрый старт";
/** Открытая страница без входа: ссылок в кабинет нет (кабинет передаёт свой `primery` с адресом раздела ключей). */
const DEFAULT_PRIMERY = { serverNone: false, canCreate: false, keysHref: null };
const withPrimery = (items: { id: string; text: string }[]): { id: string; text: string }[] => {
  const i = items.findIndex((t) => tocLabel(t.text) === AFTER_SECTION);
  const p = { id: PRIMERY_ID, text: "Примеры кода" };
  return i < 0 ? [p, ...items] : [...items.slice(0, i + 1), p, ...items.slice(i + 1)];
};

/** `share` — в кабинете: показать открытую ссылку, чтобы партнёр отдал её своему программисту. `primery` — что знает страница про ключи партнёра. */
export function ApiDocs({ md = PARTNER_API_DOC_MD, share = false, primery = DEFAULT_PRIMERY }: { md?: string; share?: boolean; primery?: Pick<PrimeryKodaProps, "serverNone" | "canCreate" | "keysHref"> }) {
  const blocks = parse(md);
  const items = withPrimery(toc(blocks));
  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-3 border-b border-secondary pb-5 md:flex-row md:items-start md:justify-between">
        <div>
          <div role="heading" aria-level={1} className="text-display-xs font-semibold text-primary">
            Инструкция для программиста
          </div>
          {share && (
            <div className="mt-2 text-sm text-tertiary">
              Ссылка без входа, для вашего программиста:{" "}
              <a href={PUBLIC_DOCS_HREF} className="font-semibold text-brand-secondary underline-offset-2 hover:underline">
                {SITE_HOST}{PUBLIC_DOCS_HREF}
              </a>
            </div>
          )}
        </div>
      </div>

      <details className="group rounded-xl border border-secondary bg-primary shadow-xs lg:hidden">
        <summary className="flex min-h-11 cursor-pointer list-none items-center justify-between px-4 text-sm font-semibold text-primary">
          Разделы
          <span aria-hidden className="text-tertiary transition group-open:rotate-180">▾</span>
        </summary>
        <nav aria-label="Разделы документации" className="border-t border-secondary p-2">
          <Toc items={items} />
        </nav>
      </details>

      <div className="lg:grid lg:grid-cols-[minmax(0,1fr)_220px] lg:items-start lg:gap-8">
        <div className="flex min-w-0 flex-col gap-6">
          {sections(blocks).map((s) => (
            <Fragment key={s.id}>
              <section id={s.id} aria-label={s.title ?? "Что это"} className="card flex scroll-mt-24 flex-col gap-4">
                {s.title && <Heading>{s.title.replace(/`/g, "")}</Heading>}
                {s.blocks.map((b, i) => (
                  <BlockView key={i} b={b} />
                ))}
              </section>
              {s.title && tocLabel(s.title) === AFTER_SECTION && (
                <section id={PRIMERY_ID} aria-label="Примеры кода" className="card flex scroll-mt-24 flex-col gap-4">
                  <Heading>Примеры кода</Heading>
                  <PrimeryKoda {...primery} />
                </section>
              )}
            </Fragment>
          ))}
        </div>
        <nav aria-label="Разделы документации" className="sticky top-8 hidden lg:block">
          <div className="px-3 pb-2 text-xs font-semibold text-quaternary">Разделы</div>
          <Toc items={items} />
        </nav>
      </div>
    </div>
  );
}
