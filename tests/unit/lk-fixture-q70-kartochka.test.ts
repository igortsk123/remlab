import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { fmtDateTime } from "@/lib/admin/dates";
import { checkStateLine, ownerStatus } from "@/lib/mesh-audit/marks";
import { MAX_MANUAL_REDO, PENDING_STATUSES } from "@/lib/mesh-audit/rules";
import {
  KARTOCHKA_VHOD, KARTOCHKA_VID, MAKET_DOPOLNENIE, MAKET_STROKI, PEREDELOK_V_MAKETE, PODPIS_MAKETA, RASHOZHDENIYA,
  kogda, proverit, rub, sobratVid, tekstyVida, type KartochkaVhod,
} from "./fixtures/lk/q70/kartochka";

// Z3111, задача плана Астры №361 (тип А, q70, состояние kartochka): данные состояния и ожидаемый вид. Без базы и сети.

const kopiya = (): KartochkaVhod => structuredClone(KARTOCHKA_VHOD) as KartochkaVhod;
const zamenennye = (a: string[], b: string[]): [string, string][] => {
  expect(b.length).toBe(a.length);
  return a.flatMap((s, i) => (s === b[i] ? [] : [[s, b[i]!] as [string, string]]));
};
const read = (p: string): string => readFileSync(path.join(process.cwd(), p), "utf8");

/** Вход про первую переделку: одно «Брак», первая переделка в очереди. */
function pervayaPeredelka(): KartochkaVhod {
  const v = kopiya();
  v.card.item.manualAttempts = 1;
  v.card.item.attempt = 1;
  v.card.item.note = "спинка кривая";
  v.card.notes = [{ ...v.card.notes[0]!, body: "спинка кривая", createdAt: v.istoriya[0]!.kogda }];
  v.card.decision = { ...v.card.decision!, manualAttemptNo: 1, comment: "спинка кривая", createdAt: v.istoriya[0]!.kogda };
  v.istoriya = [v.istoriya[0]!, { vid: "peredelka", nomer: 1, sostoyanie: "v-ocheredi", kogda: "2026-12-28T14:03:00Z" }];
  return v;
}

describe("входные данные", () => {
  it("согласованы: проверка пуста", () => {
    expect(proverit(KARTOCHKA_VHOD)).toEqual([]);
    expect(proverit(pervayaPeredelka())).toEqual([]);
  });

  it("согласованы с настоящим кодом: итог владельца, строка состояния, лимит переделок, очередь", () => {
    const { item, decision } = KARTOCHKA_VHOD.card;
    expect(ownerStatus(item)).toBe("brak");
    expect(item.reviewState).toBe("brak");
    expect(PENDING_STATUSES.has(item.status)).toBe(true);
    expect(checkStateLine(item)).toEqual({ text: `на переделке ${item.manualAttempts} из ${MAX_MANUAL_REDO}`, tone: "bad" });
    expect(item.manualAttempts).toBe(MAX_MANUAL_REDO);                     // обе ручные переделки потрачены — следующий «Брак» уже «нужна замена»
    expect(decision).toMatchObject({ verdict: "redo", manualAttemptNo: item.manualAttempts, reviewer: item.markBy });
  });

  it("одно поколение: отметка, замечание и решение ссылаются друг на друга", () => {
    const { card } = KARTOCHKA_VHOD;
    expect(card.marks).toHaveLength(card.marksTotal);
    expect(card.notes).toHaveLength(card.notesTotal);
    expect(card.marks[0]).toMatchObject({ mark: "bad", applied: true, decisionId: card.decision!.id });
    expect(card.notes[0]!.body).toBe(card.item.note);
    expect(card.item.redoneAt).toBe(card.item.generatedAt);                // текущая модель — результат первой переделки
  });

  it("только вымышленное: адреса на .example, имена — «Анна» и «конвейер», ни почты, ни ключей, ни настоящих телефонов", () => {
    const text = JSON.stringify(KARTOCHKA_VHOD);
    const hosts = [...text.matchAll(/https?:\/\/([^/"]+)/g)].map((m) => m[1]!);
    expect(hosts.length).toBeGreaterThan(0);
    for (const h of hosts) expect(h.endsWith(".example"), h).toBe(true);
    expect(text).not.toMatch(/[\w.+-]+@[\w-]+\.\w+/);
    expect(text).not.toMatch(/(?:sk|pk|ghp|xox[bp])[-_][A-Za-z0-9]{8,}|password|token|secret/i);
    expect(text).not.toMatch(/\+?\d[\d\s()-]{9,}\d/);
    const lyudi = new Set([KARTOCHKA_VHOD.card.item.markBy, KARTOCHKA_VHOD.card.decision!.reviewer, ...KARTOCHKA_VHOD.card.marks.map((m) => m.reviewer), ...KARTOCHKA_VHOD.card.notes.map((n) => n.reviewer),
      ...KARTOCHKA_VHOD.istoriya.flatMap((z) => (z.vid === "brak" ? [z.kto] : []))]);
    expect([...lyudi]).toEqual(["Анна"]);
  });

  it("переносятся как JSON без потерь; сборка вида входные не меняет и повторяется", () => {
    expect(JSON.parse(JSON.stringify(KARTOCHKA_VHOD))).toEqual(KARTOCHKA_VHOD);
    const v = kopiya();
    const before = JSON.stringify(v);
    const a = sobratVid(v);
    expect(JSON.stringify(v)).toBe(before);
    expect(sobratVid(v)).toEqual(a);
    expect(proverit(v)).toEqual([]);
    expect(JSON.stringify(v)).toBe(before);
  });

  it("неправильные входные ловятся: каждая поломка — своя причина", () => {
    const cases: [string, (v: KartochkaVhod) => void, RegExp][] = [
      ["итог владельца не «брак» при отметке «брак»", (v) => { v.card.item.reviewState = "proveren"; }, /итог владельца/],
      ["номер переделки в решении другой", (v) => { v.card.decision!.manualAttemptNo = 1; }, /номер переделки в решении 1/],
      ["идёт переделка, а решения нет", (v) => { v.card.decision = null; }, /решения нет/],
      ["переделок больше лимита кода", (v) => { v.card.item.manualAttempts = MAX_MANUAL_REDO + 1; }, /по коду от 0 до 2/],
      ["замечание карточки не из журнала", (v) => { v.card.item.note = "другое"; }, /замечание карточки/],
      ["журнал короче заявленного", (v) => { v.card.marksTotal = 0; }, /marksTotal/],
      ["переделка на шаге «Выбор»", (v) => { v.put3d = ["peredelka", "ok", "ok", "ok", "peredelka"]; }, /только у шага «Модель»/],
      ["шаг «Модель» ✓ при переделке в очереди", (v) => { v.put3d = ["ok", "ok", "ok", "ok", "ok"]; }, /не согласованы/],
      ["статус «open» при шаге «Модель» с переделкой", (v) => { v.card.item.status = "open"; }, /не согласованы/],
      ["в истории лишнее «Брак»", (v) => { v.istoriya = [{ vid: "brak", kto: "Анна", kogda: "2026-12-27T10:00:00Z", zamechanie: "x" }, ...v.istoriya]; }, /в истории «Брак» 3/],
      ["переделок в карточке меньше, чем пар в истории", (v) => { v.card.item.manualAttempts = 1; v.card.decision!.manualAttemptNo = 1; }, /в истории «Брак» 2, переделок 2, в карточке 1/],
      ["номера переделок не подряд", (v) => { (v.istoriya[1] as { nomer: number }).nomer = 2; }, /не подряд/],
      ["в очереди не последняя переделка", (v) => { (v.istoriya[1] as { sostoyanie: string }).sostoyanie = "v-ocheredi"; }, /только последняя/],
      ["история не по времени", (v) => { v.istoriya = [v.istoriya[2]!, v.istoriya[1]!, v.istoriya[0]!, v.istoriya[3]!]; }, /не по возрастанию/],
      ["время события не ISO", (v) => { (v.istoriya[0] as { kogda: string }).kogda = "вчера"; }, /не ISO/],
      ["цена отрицательная", (v) => { v.tovar.price = -1; }, /цена/],
      ["габарит нулевой", (v) => { v.tovar.gabarity = [204, 0, 88]; }, /габариты/],
      ["нет названия", (v) => { v.card.item.name = null; }, /названия или артикула/],
    ];
    for (const [name, broke, rx] of cases) {
      const v = kopiya();
      broke(v);
      expect(proverit(v).join(" | "), name).toMatch(rx);
    }
  });
});

describe("ожидаемый вид", () => {
  it("из входных собирается ровно вид макета", () => {
    expect(sobratVid(KARTOCHKA_VHOD)).toEqual(KARTOCHKA_VID);
  });

  it("покрывает все 35 строк выгрузки (кроме подписи макета) и не добавляет своих; цена и значки — из разметки макета", () => {
    expect(MAKET_STROKI).toHaveLength(35);
    expect(MAKET_STROKI.at(-1)).toBe(PODPIS_MAKETA);
    const vid = new Set(tekstyVida(sobratVid(KARTOCHKA_VHOD)));
    for (const s of MAKET_STROKI.filter((x) => x !== PODPIS_MAKETA)) expect(vid.has(s), `в виде нет строки макета «${s}»`).toBe(true);
    const dozvoleno = new Set([...MAKET_STROKI, ...MAKET_DOPOLNENIE]);
    for (const s of vid) expect(dozvoleno.has(s), `в виде лишняя строка «${s}»`).toBe(true);
    expect(vid.has(PODPIS_MAKETA)).toBe(false);
  });

  it("меняется вслед за входными, по одному полю: только нужные строки", () => {
    const cases: [string, (v: KartochkaVhod) => void, [string, string][]][] = [
      ["номер товара", (v) => { v.nomer = 7; }, [["#5 · Диван-кровать Мелоди серый", "#7 · Диван-кровать Мелоди серый"]]],
      ["название", (v) => { v.card.item.name = "Стул Тест"; }, [["#5 · Диван-кровать Мелоди серый", "#5 · Стул Тест"]]],
      ["магазин", (v) => { v.magazin = "Hoff.example"; }, [["Divan.ru · артикул 80412345 · попытка 2", "Hoff.example · артикул 80412345 · попытка 2"]]],
      ["артикул", (v) => { v.card.item.sku = "111"; }, [["Divan.ru · артикул 80412345 · попытка 2", "Divan.ru · артикул 111 · попытка 2"]]],
      ["попытка", (v) => { v.card.item.attempt = 3; }, [["Divan.ru · артикул 80412345 · попытка 2", "Divan.ru · артикул 80412345 · попытка 3"]]],
      ["цена", (v) => { v.tovar.price = 1500; }, [["38 490 ₽", "1 500 ₽"]]],
      ["наличие", (v) => { v.tovar.nalichie = "есть"; }, [["нет", "есть"]]],
      ["габариты", (v) => { v.tovar.gabarity = [100, 50, 40]; }, [["204 × 92 × 88 см", "100 × 50 × 40 см"]]],
      ["фид", (v) => { v.tovar.fid = "запасной"; }, [["основной", "запасной"]]],
      ["текст замечания", (v) => { v.card.item.note = "ножки разные"; v.card.notes[0]!.body = "ножки разные"; }, [["спинка кривая, подлокотник справа плоский", "ножки разные"]]],
      ["кто сохранил", (v) => { v.card.notes[0]!.reviewer = "Борис"; }, [["Сохранено · 30 дек 11:40 · Анна", "Сохранено · 30 дек 11:40 · Борис"]]],
      ["когда сохранил", (v) => { v.card.notes[0]!.createdAt = "2026-12-30T23:59:00Z"; }, [["Сохранено · 30 дек 11:40 · Анна", "Сохранено · 30 дек 23:59 · Анна"]]],
      ["замечание истории", (v) => { (v.istoriya[0] as { zamechanie: string }).zamechanie = "шов"; }, [["✕ Брак — «спинка кривая»", "✕ Брак — «шов»"]]],
      ["кто забраковал", (v) => { (v.istoriya[2] as { kto: string }).kto = "Борис"; }, [["30 дек 11:40 · Анна", "30 дек 11:40 · Борис"]]],
    ];
    const base = tekstyVida(sobratVid(KARTOCHKA_VHOD));
    for (const [name, change, expected] of cases) {
      const v = kopiya();
      change(v);
      expect(zamenennye(base, tekstyVida(sobratVid(v))), name).toEqual(expected);
    }
  });

  it("первая переделка: подписи считаются по номеру, а не вписаны", () => {
    const vid = sobratVid(pervayaPeredelka());
    expect(vid.plashka).toEqual({ tekst: "переделка 1 из 3", ton: "wa" });
    expect(vid.put3d.shagi.at(-1)).toEqual({ znachok: "1", nazvanie: "Модель · переделка 1 из 3", ton: "w" });
    expect(vid.istoriya.stroki.map((s) => s.tekst)).toEqual(["✕ Брак — «спинка кривая»", "Переделка 1 из 3 — в очереди"]);
    expect(vid.zamechanie).toEqual({ podpis: "Что не так", tekst: "спинка кривая", sohraneno: "Сохранено · 28 дек 14:02 · Анна" });
  });

  it("без замечания и без отметки: блок «Что не так» не рисуется, отметки нет; пустая история — пустой список", () => {
    const v = kopiya();
    v.card.item.note = null; v.card.notes = []; v.card.notesTotal = 0;
    v.card.item.mark = null; v.card.item.markBy = null;
    v.istoriya = [];
    const vid = sobratVid(v);
    expect(vid.zamechanie).toBeNull();
    expect(vid.otmetka).toBeNull();
    expect(vid.istoriya.stroki).toEqual([]);
    expect(vid.istoriya.zagolovok).toBe("История");
  });

  it("не применённое замечание (устарело) в «Сохранено» не попадает: берётся последнее применённое", () => {
    const v = kopiya();
    v.card.notes = [v.card.notes[0]!, { id: 22, body: "старая вкладка", reviewer: "Борис", applied: false, reason: "stale", createdAt: "2026-12-30T12:00:00Z" }];
    v.card.notesTotal = 2;
    expect(sobratVid(v).zamechanie?.sohraneno).toBe("Сохранено · 30 дек 11:40 · Анна");
  });

  it("переделка запрошена, но в очередь ещё не ушла (redo_requested): плашка и шаг те же, код пишет «уйдёт на переделку»", () => {
    const v = kopiya();
    v.card.item.status = "redo_requested";
    expect(proverit(v)).toEqual([]);
    expect(checkStateLine(v.card.item)).toEqual({ text: "брак · уйдёт на переделку 2 из 2", tone: "bad" });
    expect(sobratVid(v)).toEqual(KARTOCHKA_VID);
  });

  it("плашки нет, если переделка не идёт; отметка «ок» показывается", () => {
    const v = kopiya();
    v.card.item.status = "open"; v.card.item.mark = "ok"; v.card.item.reviewState = "proveren";
    v.put3d = ["ok", "ok", "ok", "ok", "ok"];
    const vid = sobratVid(v);
    expect(vid.plashka).toBeNull();
    expect(vid.otmetka).toBe("ok");
    expect(vid.put3d.shagi.map((s) => s.znachok)).toEqual(["✓", "✓", "✓", "✓", "✓"]);
    expect(vid.put3d.shagi.at(-1)?.nazvanie).toBe("Модель");
  });

  it("дата и время: как в макете, по Лондону; граница суток не врёт", () => {
    expect(kogda("2026-12-30T11:40:00Z")).toBe("30 дек 11:40");
    expect(kogda("2026-12-30T23:59:00Z")).toBe("30 дек 23:59");
    expect(kogda("2026-12-31T00:00:00Z")).toBe("31 дек 00:00");
    expect(kogda("2026-12-28T14:02:00Z")).toBe("28 дек 14:02");
  });

  it("цена: тысячи через пробел; нецелая и отрицательная — отказ", () => {
    expect(rub(38_490)).toBe("38 490");
    expect(rub(0)).toBe("0");
    expect(rub(999)).toBe("999");
    expect(rub(1_000)).toBe("1 000");
    expect(rub(1_234_567)).toBe("1 234 567");
    for (const bad of [-1, 1.5, Number.NaN, Number.POSITIVE_INFINITY]) expect(() => rub(bad), String(bad)).toThrow(RangeError);
  });
});

describe("где макет и код расходятся (вписано в фикстуру, не спрятано)", () => {
  it("четыре расхождения, у каждого заполнены все поля", () => {
    expect(RASHOZHDENIYA).toHaveLength(4);
    for (const r of RASHOZHDENIYA) for (const k of ["chto", "maket", "kod", "reshaet"] as const) expect(r[k].length, `${r.chto}: ${k}`).toBeGreaterThan(5);
  });

  it("сколько переделок: макет «из 3», код «из 2» — как только их сведут, тест покраснеет и подскажет обновить фикстуру", () => {
    expect(PEREDELOK_V_MAKETE).toBe(3);
    expect(MAX_MANUAL_REDO).toBe(2);
    expect(checkStateLine(KARTOCHKA_VHOD.card.item)?.text).toBe("на переделке 2 из 2");
    expect(sobratVid(KARTOCHKA_VHOD).plashka?.tekst).toBe("переделка 2 из 3");
  });

  it("дата: общий вид «Админа» с запятой, макет без неё", () => {
    expect(fmtDateTime("2026-12-30T11:40:00Z")).toBe("30 дек, 11:40");
    expect(kogda("2026-12-30T11:40:00Z")).not.toBe(fmtDateTime("2026-12-30T11:40:00Z"));
  });

  it("история: ручка карточек отдаёт журнал только по текущему поколению, а в карточке нет цены, наличия, габаритов и фида", () => {
    const src = read("lib/mesh-audit/repo-cards.ts");
    expect(src.match(/generationKey !== gen\.get\(r\.itemId\)/g)?.length ?? 0).toBeGreaterThanOrEqual(2);
    for (const k of ["price", "nalichie", "gabarity", "fid", "istoriya"]) expect(k in KARTOCHKA_VHOD.card.item, k).toBe(false);
    expect(KARTOCHKA_VHOD.istoriya.length).toBeGreaterThan(KARTOCHKA_VHOD.card.marks.length);      // в истории больше, чем в журнале карточки
  });
});
