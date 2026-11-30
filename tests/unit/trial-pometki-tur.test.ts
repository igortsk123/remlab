import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { trialBundle } from "@/contracts/trial-bundle";
import { resultRoomNotes } from "@/lib/trial/owner-check";
import { bundleOf } from "./_trial-bundle-db";

// ПРАВКИ ЧЕЛОВЕКА У КОМНАТ В ТУРЕ (совет 107 § 1, 112): строки под планом «Планировка» — те же, что пометки Э4. Правило одно: общий пример
// `tests/fixtures/trial-pometki-komnat.json` сверяют Э4 (`resultRoomNotes`, здесь) и сборщик тура (`trial_bundle.pometki`, test_trial_bundle.py).
// Страница: настоящий код `index.html` между метками TR POMETKI (вырезан) на заглушках. КОНТРОЛЬ «минус»: `POMETKI_PAGE=<index.html из 6163dc037>` — красный.
const fx = JSON.parse(readFileSync("tests/fixtures/trial-pometki-komnat.json", "utf8")) as { result: unknown; ozhidaem: unknown[] };
const html = readFileSync(process.env.POMETKI_PAGE || "tools/scout/flat215-demo/index.html", "utf8");
const a = html.indexOf("// TR POMETKI START");
const src = a < 0 ? "" : html.slice(a, html.indexOf("// TR POMETKI END", a));

type Note = { room?: string; name?: string; tone?: string; text?: unknown; textEn?: string };
type Box = { html: string; insertAdjacentHTML: (p: string, h: string) => void };
function page(o: { en?: boolean; key?: string; pometki?: Note[] | null }): string {
  const D = { trial: { job_id: "j", ...(o.pometki ? { pometki: o.pometki } : {}) },
    apartment_rooms: [{ id: "kitchen", titleRu: "Кухня", titleEn: "Kitchen" }, { id: "bedroom-1", titleRu: "Спальня", titleEn: "Bedroom" }] };
  const stubs: Record<string, unknown> = {
    D, TR_EN: () => !!o.en, trKey: () => o.key ?? "K".repeat(22),
    trRoom: (id: string) => D.apartment_rooms.find((r) => r.id === id),
    escHtml: (s: string) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;"),
  };
  const names = Object.keys(stubs);
  const f = new Function(...names, `${src}\nreturn trPlanPometki;`)(...names.map((n) => stubs[n])) as (b: Box) => void;
  const box: Box = { html: "", insertAdjacentHTML(_p: string, x: string) { this.html += x; } };
  f(box);
  return box.html;
}
const rows = (h: string) => [...h.matchAll(/data-tr-pometka="(\w+)"><span class="dot"><\/span><span>(.*?)<\/span><\/div>/g)].map((m) => `${m[1]}|${m[2]}`);
const PM: Note[] = [
  { room: "kitchen", tone: "grey", text: "по вашим цифрам (на плане было 8,1 м²)", textEn: "from your figures (the plan had 8.1 m²)" },
  { room: "bedroom-1", tone: "yellow", text: "ваш размер 4,2 × 3,1 м не получилось уложить — поправьте" },
];

describe("пометки комнат: одно правило для Э4 и тура", () => {
  it("Э4 (resultRoomNotes) на общем примере = ожидаемое (то же сверяет сборщик тура)", () => {
    expect(resultRoomNotes(fx.result).map(({ name, ...x }) => (x.id ? x : { ...x, name }))).toEqual(fx.ozhidaem);   // имя — только у правки без комнаты
  });
});

describe("контракт пакета тура: trial.pometki", () => {
  const ok = (pometki: unknown) => trialBundle.safeParse(bundleOf("A".repeat(22), { trial: { job_id: "A".repeat(22), ...(pometki === undefined ? {} : { pometki }) } })).success;
  it("пакет с пометками принят, старый без поля — тоже; кривой тон / пустой или длиннее 400 текст — нет (сборщик режет до 400 сам)", () => {
    expect(ok(PM)).toBe(true);
    expect(ok(undefined)).toBe(true);
    expect(ok([{ room: "kitchen", tone: "red", text: "x" }])).toBe(false);
    expect(ok([{ room: "kitchen", tone: "grey", text: "" }])).toBe(false);
    expect(ok([{ room: "kitchen", tone: "grey", text: "x".repeat(400) }])).toBe(true);
    expect(ok([{ room: "kitchen", tone: "grey", text: "x".repeat(401) }])).toBe(false);
  });
});

describe("тур: строки под планом", () => {
  it("функция есть в странице", () => expect(src).toContain("function trPlanPometki(box)"));
  it("агент, RU: серая и жёлтая строки с именем комнаты, по порядку", () => {
    expect(rows(page({ pometki: PM }))).toEqual([
      "grey|<b>Кухня</b> — по вашим цифрам (на плане было 8,1 м²)",
      "yellow|<b>Спальня</b> — ваш размер 4,2 × 3,1 м не получилось уложить — поправьте",
    ]);
  });
  it("EN: textEn и английское имя; нет textEn (старое задание) — русский текст", () => {
    expect(rows(page({ en: true, pometki: PM }))).toEqual([
      "grey|<b>Kitchen</b> — from your figures (the plan had 8.1 m²)",
      "yellow|<b>Bedroom</b> — ваш размер 4,2 × 3,1 м не получилось уложить — поправьте",
    ]);
  });
  it("правка без комнаты плана (room пустой) — имя строки таблицы с номером", () => {
    expect(rows(page({ pometki: [{ room: "", name: "Кладовая 5", tone: "yellow", text: "комната с этим номером на плане не сошлась" }] })))
      .toEqual(["yellow|<b>Кладовая 5</b> — комната с этим номером на плане не сошлась"]);
  });
  it("покупатель (нет ключа k) — строк нет; правок нет / старый пакет без поля — строк нет", () => {
    expect(page({ key: "", pometki: PM })).toBe("");
    expect(page({ pometki: null })).toBe("");
    expect(page({ pometki: [] })).toBe("");
  });
  it("чужие формы пропускаются, текст экранируется, комната без имени — только текст", () => {
    const h = page({ pometki: [null as unknown as Note, { tone: "red", text: "x" }, { tone: "grey", text: "  " }, { tone: "grey", text: 5 },
      { room: "nety", tone: "yellow", text: "<b>не сходится</b>" }] });
    expect(rows(h)).toEqual(["yellow|&lt;b>не сходится&lt;/b>"]);
  });
});
