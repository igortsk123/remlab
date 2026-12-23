import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { AUTO_GO_REQUEST, chooseByHuman, komnatyAutoGo } from "@/lib/trial/komnaty-auto";
import { trialKomnatyShow } from "@/lib/trial/config";
import { needKvartira } from "@/lib/trial/repo-komnaty";
import { textOf } from "@/lib/trial/i18n";

// Владелец 30.11 (TG 2333): таблицу комнат человеку не показывать, система сама жмёт «Далее». Решение — одна чистая функция `komnatyAutoGo`
// (применяет её `repo-komnaty.ts:acceptWorkerKomnaty`), выключатель `TRIAL_KOMNATY_SHOW=1` возвращает таблицу как раньше.
type D = Parameters<typeof komnatyAutoGo>[0];
const one: D = { kvartiry: undefined, vyborNuzhen: undefined } as unknown as D;
const env = (v?: string) => ({ TRIAL_KOMNATY_SHOW: v }) as unknown as NodeJS.ProcessEnv;
const several = (vybor: boolean): D => ({ vyborNuzhen: vybor, kvartiry: [{ apt: 1 }, { apt: 2 }] }) as unknown as D;

describe("таблица комнат: система сама делает «Далее»", () => {
  it("по умолчанию (показ выключен): «Далее» за человека; пауза таймера из-за этого нулевая", () => {
    expect(komnatyAutoGo(one, trialKomnatyShow(env()))).toBe(true);
    expect(komnatyAutoGo(several(false), trialKomnatyShow(env()))).toBe(true);   // квартиры несколько, но одна совпала с общей — выбора человека нет
  });
  it("−контроль: TRIAL_KOMNATY_SHOW=1 — таблица как раньше, «Далее» не за человека", () => {
    expect(trialKomnatyShow(env("1"))).toBe(true);
    expect(komnatyAutoGo(one, trialKomnatyShow(env("1")))).toBe(false);
    for (const v of [undefined, "", "0", "true", "yes"]) expect(trialKomnatyShow(env(v))).toBe(false);   // только «1»
  });
  it("квартиру выбирает человек (vyborNuzhen и квартир ≥ 2): таблица остаётся, система не выбирает наугад", () => {
    expect(chooseByHuman(several(true))).toBe(true);
    expect(komnatyAutoGo(several(true), false)).toBe(false);
    expect(chooseByHuman({ vyborNuzhen: true, kvartiry: [{ apt: 1 }] } as unknown as D)).toBe(false);   // одна квартира — выбирать нечего
    expect(chooseByHuman(null)).toBe(false);
  });
  it("«Далее» человека по-прежнему требует выбора квартиры там же, где требовал (общее условие)", () => {
    expect(needKvartira(several(true) as never, undefined)).toBe(true);
    expect(needKvartira(several(true) as never, 2)).toBe(false);
    expect(needKvartira(one as never, undefined)).toBe(false);
  });
  it("приём таблицы: сервер ставит go без правок, показ = «Далее» по времени, задание сразу на очередь; иначе wait (по коду)", () => {
    const src = readFileSync("lib/trial/repo-komnaty.ts", "utf8");
    const accept = src.slice(src.indexOf("export async function acceptWorkerKomnaty"), src.indexOf("export async function sverkaKomnaty"));
    expect(accept).toContain("komnatyAutoGo(doc, show)");
    expect(accept).toContain("komnaty_state = 'go'");
    expect(accept).toContain("komnaty_go_at = coalesce(komnaty_go_at, now())");
    expect(accept).toContain("komnaty_shown_at = coalesce(komnaty_shown_at, now())");   // и показ, и «Далее» — один now() в одном запросе
    expect(accept).toContain("next_run_at = now()");
    expect(accept).toContain("komnaty_state = 'wait'");                                  // ручная таблица осталась
    expect(AUTO_GO_REQUEST).toBe("auto-komnaty-go");
  });
  // Страница ожидания при авто-«Далее»: человек таблицу не видел — ни «спасибо», ни «таблицы» (директор 30.11, vlit18); при показе таблицы — прежний текст
  it("тексты ожидания: авто — без «спасибо» и «таблицы», планировка, не 3D (владелец 23.12, TG 4837/4838) (RU и EN); с таблицей — прежние", () => {
    for (const lang of ["ru", "en"] as const) {
      const k = textOf(lang).komnaty;
      for (const x of [k.buildingAuto, k.buildingNoteAuto]) expect(x.toLowerCase()).not.toMatch(/спасибо|таблиц|thank|table/);
      for (const x of [k.buildingAuto, k.buildingNoteAuto]) expect(x).not.toMatch(/3D/);          // 3D ещё не начиналось: идёт чтение листа и планировка
      expect(k.buildingAuto).toMatch(/планировк|floor plan/);
      expect(k.buildingNoteAuto).toMatch(/планировк|floor plan/);
    }
    expect(textOf("ru").komnaty.buildingAuto).toBe("Строим планировку");
    expect(textOf("ru").komnaty.buildingNoteAuto).toBe("Строим планировку по вашему листу.");
    // −контроль: прежние тексты на месте (показ таблицы через TRIAL_KOMNATY_SHOW=1)
    expect(textOf("ru").komnaty.building).toBe("Строим план");
    expect(textOf("ru").komnaty.buildingNote).toBe("Спасибо — строим план по вашей таблице.");
    expect(textOf("en").komnaty.buildingNote).toBe("Thanks — we're building the plan from your table.");
  });
  it("страница выбирает текст по km.auto; сервер отдаёт auto только при «Далее» от системы (по коду)", () => {
    const page = readFileSync("components/trial/TrialStatus.tsx", "utf8");
    expect(page).toContain("km.auto ? t.komnaty.buildingNoteAuto : t.komnaty.buildingNote");
    expect(page).toContain("km.auto ? t.komnaty.buildingAuto : t.komnaty.building");
    const view = readFileSync("lib/trial/repo-public.ts", "utf8");
    expect(view).toContain("auto: r.komnaty_state === \"go\" && r.komnaty_auto === true");
    expect(view).toContain("j.komnaty_pravki->>'request_id' = ${AUTO_GO_REQUEST}");
  });
});
