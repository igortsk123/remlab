import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// В ТУРЕ ПРОБЫ НЕТ ВХОДА «ОБУСТРОИТЬ КАК ЕСТЬ / ВСЁ» (владелец TG 2316/2319, 29.11: «убери это пока — расстановка мебели у нас только когда
// сохранили планировку и нажали Далее»; «не должно быть двоякости»). Ни у агента с ключом, ни без. Серверный путь (`/api/trial/<id>/rebuild`, воркер
// `rebuilds`) цел — скрыт только вход на странице, одной строкой-флагом `TR_FURNISH_OFF` («TG 2316: временно»).
// Тест гоняет настоящий код страницы (функции вырезаны из index.html) на заглушках; контроль «минус» — тот же код с флагом false
// показывает кнопки (так тест красный на прежней странице, а не пустой).
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const at = (from: string, to: string) => { const i = html.indexOf(from); expect(i, from).toBeGreaterThanOrEqual(0); return html.slice(i, html.indexOf(to, i)); };

const KEY = "ZZvx295N6i06Piy_QeUkYg";
const flagLine = at("const TR_FURNISH_OFF=", "\n");
const canSrc = at("function trCanFurnish(){", "\n");
const notesSrc = at("function trPlanNotes(box){", "\n}\n") + "\n}";
const furnishSrc = at("async function trFurnish(want){", "\n}\n") + "\n}";

type Cfg = { key: string; flagOff: boolean; en: boolean; waiting: string[] };
function page(c: Cfg) {
  const fetched: string[] = [];
  const rooms: Record<string, { titleRu: string; titleEn: string }> = {
    "bedroom-1": { titleRu: "Спальня 1", titleEn: "Bedroom 1" }, "bedroom-2": { titleRu: "Спальня 2", titleEn: "Bedroom 2" } };
  const TRB = { state: "idle", want: null as unknown, err: "", base: 0 };
  const code = `${c.flagOff ? flagLine : flagLine.replace("=true", "=false")}\n${canSrc}\n${notesSrc}\n${furnishSrc}\nreturn {trCanFurnish, trPlanNotes, trFurnish};`;
  const stubs = {
    trKey: () => c.key, TRB, TRE: { state: "idle" }, TRO: { on: false }, trListingBusy: () => false, tcfBusy: () => false,
    TR_EN: () => c.en, trAwaiting: () => c.waiting, trRebuilding: () => false, trRoom: (id: string) => rooms[id],
    escHtml: (t: string) => String(t), trJobId: () => "a".repeat(22), trRedraw: () => {}, trSave: () => {}, trFail: () => {},
    trialPoll: () => {}, trReqId: () => "r", fetch: async (u: string) => { fetched.push(u); return { status: 202, json: async () => ({}) }; } };
  const names = Object.keys(stubs);
  const api = new Function(...names, code)(...names.map((n) => (stubs as Record<string, unknown>)[n]));
  const box = { html: "", insertAdjacentHTML(_p: string, h: string) { this.html += h; } };
  return { api, box, fetched };
}

describe("тур пробы: «Обустроить как есть / всё» — входа нет", () => {
  it("флаг включён, комментарий со ссылкой на решение владельца", () => {
    expect(flagLine).toBe("const TR_FURNISH_OFF=true;");
    expect(html).toMatch(/TG 2316: временно/);
    expect(canSrc).toContain("!TR_FURNISH_OFF&&");
  });

  for (const en of [false, true]) {
    for (const key of [KEY, ""]) {
      const tag = `${en ? "EN" : "RU"}, ${key ? "с ключом агента" : "без ключа"}`;
      it(`trCanFurnish() = false (${tag})`, () => {
        expect(page({ key, flagOff: true, en, waiting: ["bedroom-1"] }).api.trCanFurnish()).toBe(false);
      });

      it(`пометки под планом — только причина, без кнопок (${tag}; одна и две комнаты)`, () => {
        for (const waiting of [["bedroom-1"], ["bedroom-1", "bedroom-2"]]) {
          const p = page({ key, flagOff: true, en, waiting });
          p.api.trPlanNotes(p.box);
          expect(p.box.html).toContain("data-tr-await");   // причина показана
          expect(p.box.html).toMatch(en ? /Bedroom 1/ : /Спальня 1/);
          expect(p.box.html).not.toContain("data-tr-furnish");
          expect(p.box.html).not.toMatch(/Обустроить|Furnish/);
          expect(p.box.html).not.toContain("<button");
        }
      });
    }
  }

  it("trFurnish() из страницы не стартует: запроса на сервер нет, состояние не «идёт»", async () => {
    const p = page({ key: KEY, flagOff: true, en: false, waiting: ["bedroom-1"] });
    await p.api.trFurnish("*");
    await p.api.trFurnish("bedroom-1");
    expect(p.fetched).toEqual([]);
  });

  it("КОНТРОЛЬ «минус»: с флагом false (как было) кнопки и запрос есть — тест не пустой", async () => {
    const old = page({ key: KEY, flagOff: false, en: false, waiting: ["bedroom-1", "bedroom-2"] });
    expect(old.api.trCanFurnish()).toBe(true);
    old.api.trPlanNotes(old.box);
    expect(old.box.html).toContain('data-tr-furnish="*"');
    expect(old.box.html).toContain("Обустроить всё");
    await old.api.trFurnish("*");
    expect(old.fetched.length).toBeGreaterThan(0);
    // без ключа и в прежнем виде кнопок не было
    expect(page({ key: "", flagOff: false, en: false, waiting: ["bedroom-1"] }).api.trCanFurnish()).toBe(false);
  });

  it("каждое место, где страница рисует data-tr-furnish, закрыто через trCanFurnish() — новое без замка не пройдёт", () => {
    const sites = [...html.matchAll(/data-tr-furnish/g)].map((m) => m.index!).filter((i) => {
      const line = html.slice(html.lastIndexOf("\n", i) + 1, html.indexOf("\n", i));
      return !/^\s*(\/\/|\/\*)/.test(line) && !/closest\(|getAttribute\(/.test(line);   // комментарии и перехват клика — не вывод
    });
    expect(sites.length).toBeGreaterThanOrEqual(6);   // шапка, пометки, план, окно/карточка ×2, 3D-подпись
    for (const i of sites) {
      const near = html.slice(Math.max(0, i - 700), i);
      expect(near, `data-tr-furnish @${i}: ${html.slice(i - 60, i + 40)}`).toMatch(/trCanFurnish\(\)/);
    }
  });

  it("плашка ошибки пересборки не рисует «Ещё раз» (повторить нечем); «Обновить» остаётся", () => {
    expect(at("const t=TRB_TXT[TRB.err]", "\n")).toContain("TR_FURNISH_OFF&&t[2]==='retry'?'':t[2]");
  });

  it("сервер и воркер на месте: маршрут пересборки в репозитории", () => {
    const route = readFileSync("app/api/trial/[id]/rebuild/route.ts", "utf8");
    expect(route).toContain("export async function POST");
  });
});
