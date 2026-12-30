import { readFileSync, readdirSync } from "node:fs";
import { describe, expect, it, vi } from "vitest";

// Z177-n47 ч.4–6 (без базы). 4) Кнопки в колонках действий таблиц кабинета и «Админ» — общий класс из `components/lk/table-actions.ts`
// (одна ширина у кнопок одного порядка): новая кнопка в ячейке таблицы без него — этот тест красный. 5) Подпись кнопки в таблице не зависит от ширины
// экрана (карточка ≤ 1080 px, на 1600+ места не больше — подпись `min-[1600px]:inline` обрезала «Скопировать ссылку агента»); блоки кода документации
// переносятся, а не прокручиваются вбок. 6) «Скопировать ссылку агента»: ответ видно у кнопки и плашкой внизу экрана, без ключа — неактивна заранее,
// буфер отказал — окно «Скопируйте вручную» с выделенной ссылкой (сама ссылка не в списке и не в состоянии после закрытия).
const src = (f: string) => readFileSync(f, "utf8");
const DIR = "components/lk";
const { ACT_BTN, ACT_CELL, ACT_ICON, ACT_ROW } = await import("@/components/lk/table-actions");
const { copyAgentLink, MANUAL_TEXT } = await import("@/components/lk/agent-link");

/** Открывающий тег `<Button …>` целиком: `>` внутри `{…}` (стрелки `=>`) тег не закрывает. */
function tags(s: string, name = "Button"): string[] {
  const out: string[] = [];
  for (let i = s.indexOf(`<${name}`); i >= 0; i = s.indexOf(`<${name}`, i + 1)) {
    if (/[A-Za-z.]/.test(s[i + name.length + 1] ?? "")) continue;   // <ButtonGroup…
    let d = 0, j = i;
    for (; j < s.length; j++) { const c = s[j]; if (c === "{") d++; else if (c === "}") d--; else if (c === ">" && d === 0) break; }
    out.push(s.slice(i, j + 1));
  }
  return out;
}
/** Содержимое всех ячеек таблиц файла (`<Table.Cell …>…</Table.Cell>`). */
const cells = (s: string): string[] => [...s.matchAll(/<Table\.Cell\b[\s\S]*?<\/Table\.Cell>/g)].map((m) => m[0]);
const isLink = (t: string) => /color=\{?"link-/.test(t);
const common = (t: string) => /className=\{(?:ACT_BTN|ACT_ICON|[^}]*\b(?:ACT_BTN|ACT_ICON)\b[^}]*)\}/.test(t);
const files = readdirSync(DIR).filter((f) => f.endsWith(".tsx")).map((f) => `${DIR}/${f}`);

describe("n47-4: кнопки в колонках действий таблиц — общий класс", () => {
  it("общий модуль: одна ширина у кнопок с подписью, колонка по содержимому вправо", () => {
    expect(ACT_BTN.split(" ")).toEqual(expect.arrayContaining(["min-w-28", "justify-center"]));
    expect(ACT_CELL.split(" ")).toEqual(expect.arrayContaining(["w-px", "whitespace-nowrap", "text-right"]));
    expect(ACT_ROW.split(" ")).toEqual(expect.arrayContaining(["inline-flex", "items-center", "justify-end"]));
    expect(ACT_ICON).toContain("shrink-0");
  });

  it("каждая кнопка с рамкой в ячейке таблицы (и кнопки-помощники *Btn, которые туда ставятся) берёт ACT_BTN или ACT_ICON", () => {
    const bad: string[] = [];
    let seen = 0;
    for (const f of files) {
      const s = src(f);
      for (const c of cells(s)) for (const t of tags(c)) { if (isLink(t)) continue; seen++; if (!common(t)) bad.push(`${f}: ${t.slice(0, 120)}`); }
      for (const m of s.matchAll(/const (\w+Btn) = \([^)]*\) =>[\s\S]*?(?=\n  const |\n\n)/g)) {
        if (!cells(s).some((c) => c.includes(`${m[1]}(`))) continue;
        for (const t of tags(m[0])) { seen++; if (!/ACT_BTN|ACT_ICON/.test(t)) bad.push(`${f}: ${m[1]} ${t.slice(0, 120)}`); }
      }
    }
    expect(bad).toEqual([]);
    expect(seen).toBeGreaterThanOrEqual(6);   // Счета (Оплачен, УПД), Задания (Ссылка покупателя, Чертёж, Редактор), Загрузки (значок ×2)
  });

  it("«Счета»: колонка действий — ACT_CELL, метка-состояние и кнопка — в одном ряду ACT_ROW по правому краю", () => {
    const s = src(`${DIR}/SchetaView.tsx`);
    expect(s).toContain("<Table.Cell className={ACT_CELL}>");
    expect(s.match(/<span className=\{ACT_ROW\}>/g)?.length).toBe(2);
    expect(s).toMatch(/className=\{wide \? "w-full min-h-11" : ACT_BTN\}[\s\S]*className=\{wide \? "w-full min-h-11" : ACT_BTN\}/);   // на телефоне — не ниже 44 (n54и)
  });
});

describe("n47-4б: «Задания» — «Ссылка покупателя» во всю ширину ряда «Чертёж · Редактор» (на 1600+ было 201 / 86 / 100 px)", () => {
  it("стопка кнопок растягивает верхнюю кнопку, ряд под ней — ACT_BTN", () => {
    const s = src(`${DIR}/PlansView.tsx`);
    expect(s).toContain('<span className="inline-flex flex-col items-stretch gap-1">');
    expect(s).not.toContain('<span className="inline-flex flex-col items-end gap-1">');
  });
});

describe("n47-5: на широком экране ничего не вылезает", () => {
  it("в ячейках таблиц нет подписей «по ширине экрана» (min-[1600px]:, min-[1920px]:, 2xl: …)", () => {
    for (const f of files) for (const c of cells(src(f))) expect(c, f).not.toMatch(/\b(?:min-\[1[4-9]\d\dpx\]|min-\[2\d{3}px\]|2xl):(?:inline|block|flex)/);
    expect(src(`${DIR}/UploadsView.tsx`)).not.toContain("min-[1600px]");
    // «Загрузки»: дата и браузер переносятся (на 1600/2560 таблица была шире карточки на 16–25 px)
    expect(src(`${DIR}/UploadsView.tsx`)).toContain('<Table.Cell className="min-w-[5.5rem] text-tertiary">{fmtDateTime(u.createdAt)}</Table.Cell>');
    expect(src(`${DIR}/UploadsView.tsx`)).toContain('<Table.Cell className="px-2 text-secondary">{dash(u.browser)}</Table.Cell>');
  });

  it("блоки кода документации переносятся (не прокрутка вбок)", () => {
    const s = src("components/partner-docs/CopyCode.tsx");
    const pre = tags(s, "pre")[0]!;
    expect(pre).toContain("whitespace-pre-wrap");
    expect(pre).toContain("[overflow-wrap:anywhere]");
    expect(pre).not.toContain("overflow-x-auto");
  });
});

describe("n47-6: «Скопировать ссылку агента»", () => {
  const URL_K = "https://stend.test/try/abc?k=SEKRET";
  const okFetch = vi.fn(async () => new Response(JSON.stringify({ agentUrl: URL_K }), { status: 200 })) as unknown as typeof fetch;
  const makeItem = (p: Promise<Blob>) => ({ p } as unknown as ClipboardItem);

  it("буфер принял — ok, ссылки в ответе нет", async () => {
    let put: Promise<Blob> | null = null;
    const r = await copyAgentLink("abc", { fetchFn: okFetch, makeItem, clipboard: { writeText: vi.fn(), write: async (items: ClipboardItem[]) => { put = (items[0] as unknown as { p: Promise<Blob> }).p; await put; } } });
    expect(r).toEqual({ ok: true });
    expect(await (await put!).text()).toBe(URL_K);
  });

  it("буфер отказал (write бросил) — запасной путь: окно с полем, в нём ссылка", async () => {
    const r = await copyAgentLink("abc", { fetchFn: okFetch, makeItem, clipboard: { writeText: vi.fn(), write: async () => { throw new DOMException("denied", "NotAllowedError"); } } });
    expect(r).toEqual({ ok: false, message: MANUAL_TEXT, manual: URL_K });
  });

  it("writeText бросил (нет ClipboardItem) — тоже окно с полем", async () => {
    const r = await copyAgentLink("abc", { fetchFn: okFetch, clipboard: { writeText: async () => { throw new Error("denied"); } } });
    expect(r).toEqual({ ok: false, message: MANUAL_TEXT, manual: URL_K });
  });

  it("буфера нет вовсе (небезопасный адрес) — ссылку всё равно запрашиваем по клику и даём окно", async () => {
    const f = vi.fn(okFetch);
    const r = await copyAgentLink("abc", { fetchFn: f as unknown as typeof fetch, clipboard: undefined as unknown as Clipboard });
    expect(f).toHaveBeenCalledTimes(1);
    expect(r).toEqual({ ok: false, message: MANUAL_TEXT, manual: URL_K });
  });

  it("сервер отказал (409 ключ не сохранялся) — понятная фраза, окна нет", async () => {
    const no = (async () => new Response(JSON.stringify({ error: "not_saved" }), { status: 409 })) as unknown as typeof fetch;
    const r = await copyAgentLink("abc", { fetchFn: no, makeItem, clipboard: { writeText: vi.fn(), write: async (items: ClipboardItem[]) => { await (items[0] as unknown as { p: Promise<Blob> }).p; } } });
    expect(r).toEqual({ ok: false, message: "Ключ этого задания не сохранялся — ссылки с ключом нет." });
  });

  it("экран: без ключа кнопки нет (серой без причины не бывает, Z177-n81); ответ — на кнопке 2 с и плашкой внизу экрана; окно ручного копирования — общее поле только для чтения, выделено, ссылка уходит при закрытии", () => {
    const s = src(`${DIR}/UploadsView.tsx`);
    expect(s).toContain('export const NO_KEY_HINT = "Ключ этого задания не сохранялся — ссылки нет"');
    expect(s.match(/u\.linkKey !== false &&/g)?.length).toBe(2);                    // таблица и карточка телефона: кнопка есть, только когда ключ сохранён
    expect(s).not.toMatch(/isDisabled[^\n]*Ссылки агента/);                         // отключённой серой кнопки без причины нет
    expect(s).toMatch(/iconLeading=\{copiedId === u\.id \? Check : Copy01\}/);
    expect(s).toContain("<Table.Body items={data.items} dependencies={[copiedId, tc.copied]}>");   // строки таблицы кэшируются — без этого галочка на ПК не появлялась
    expect(s).toContain('{copiedId === u.id ? "Скопировано ✓" : "Скопировать ссылку агента"}');
    expect(s).toMatch(/setTimeout\(\(\) => setCopiedId\(\(c\) => \(c === u\.id \? null : c\)\), 2000\)/);
    expect(s).toMatch(/className=\{`fixed right-4 bottom-4 left-4 z-50 rounded-lg sm:right-6 sm:bottom-6 sm:left-auto/);   // внизу справа, у колонки кнопок                // не в верху страницы за прокруткой
    expect(s).toMatch(/<ManualCopyField text=\{m\.url\}/);                              // общее поле: только для чтения, выделено целиком (`components/ui/ManualCopy.tsx`)
    expect(src(`${DIR}/../ui/ManualCopy.tsx`)).toContain("el.select()");
    expect(s).toContain("<ManualCopy m={manualShown} onClose={() => { setManual(null); tc.closeManual(); }} />");
    expect(src("lib/admin/uploads.ts")).toContain("(j.edit_key_enc is not null) as link_key");   // да/нет, без самого ключа
    expect(src("lib/admin/uploads.ts")).not.toMatch(/edit_key_enc\s+as|j\.edit_key_enc,/);
  });
});
