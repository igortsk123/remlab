import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, describe, expect, it } from "vitest";

import { AreasPlate } from "@/components/trial/AreasAsk";
import { trialAreasIn, trialAskDoc, trialAskIn, trialJobView } from "@/contracts/trial";
import { askOpen, buildAnswer, dotPos, failOf, initialValues, parseM2, showM2 } from "@/lib/trial/areas-form";
import { putAsk, readAreasState, readAsk, readAskSheet, writeAreasState } from "@/lib/trial/ask-store";
import { TEXT } from "@/lib/trial/i18n";

// «Спросить площади» (план try-ploshchadi-01) без базы: разбор числа из поля, сборка ответа, контракты, файлы вопроса, тексты макета.
const ID = "Q".repeat(22);
const K = "K".repeat(22);
const room = (n: number, name: string, areaM2: number | null = null) => ({ n, name, x: 100 * n, y: 300, areaM2 });
const ASK = { screen: "check" as const, sheet: true, answered: null, rooms: [room(1, "Кухня", 6), room(2, "Комната 1"), room(3, "Ванная", 2.7)] };

describe("число из поля", () => {
  it("запятая и точка, единицы измерения, пробелы", () => {
    expect(parseM2("6,5")).toBe(6.5);
    expect(parseM2(" 45 ")).toBe(45);
    expect(parseM2("45 м²")).toBe(45);
    expect(parseM2("45 кв.м")).toBe(45);
    expect(parseM2("")).toBeNull();
    expect(parseM2("   ")).toBeNull();
  });
  it("не число — bad", () => {
    expect(parseM2("abc")).toBe("bad");
    expect(parseM2("1,2,3")).toBe("bad");
    expect(parseM2("-5")).toBe("bad");
    expect(parseM2("12345")).toBe("bad");
  });
  it("найденное на плане показывается как в макете: «6,0», «2,7»; EN — точкой", () => {
    expect(showM2(6, "ru")).toBe("6,0");
    expect(showM2(2.7, "ru")).toBe("2,7");
    expect(showM2(6.25, "en")).toBe("6.25");
  });
  it("значок комнаты — над подписью, в процентах листа", () => {
    expect(dotPos({ x: 294, y: 313 })).toEqual({ left: "29.4%", top: "calc(31.3% - 22px)" });
  });
});

describe("ответ из формы", () => {
  const vals = (total: string, rooms: Record<number, string> = {}) => ({ total, rooms });
  it("найденное «с плана» уже стоит в поле", () => {
    expect(initialValues(ASK, "ru")).toEqual({ total: "", rooms: { 1: "6,0", 3: "2,7" } });
  });
  it("пустая форма и нетронутое «с плана» — это «пропустить», не пустая отправка", () => {
    expect(buildAnswer(ASK, vals("", {}))).toEqual({ ok: true, body: "skip" });
    expect(buildAnswer(ASK, vals("", { 1: "6,0", 3: "2,7" }))).toEqual({ ok: true, body: "skip" });
  });
  it("только общая; общая и комнаты; поправленное «с плана»", () => {
    expect(buildAnswer(ASK, vals("45"))).toEqual({ ok: true, body: { total: 45, rooms: [] } });
    expect(buildAnswer(ASK, vals("45", { 2: "14,5" }))).toEqual({ ok: true, body: { total: 45, rooms: [{ n: 2, m2: 14.5 }] } });
    const r = buildAnswer(ASK, vals("", { 1: "7", 3: "2,7" }));
    expect(r).toEqual({ ok: true, body: { total: null, rooms: [{ n: 1, m2: 7 }, { n: 3, m2: 2.7 }] } });
  });
  it("кривое число и число вне пределов — отказ на месте, с именем поля", () => {
    expect(buildAnswer(ASK, vals("пять"))).toEqual({ ok: false, field: "total", why: "bad" });
    expect(buildAnswer(ASK, vals("9"))).toEqual({ ok: false, field: "total", why: "range" });
    expect(buildAnswer(ASK, vals("", { 2: "0,3" }))).toEqual({ ok: false, field: "room:2", why: "range" });
    expect(buildAnswer(ASK, vals("", { 2: "x" }))).toEqual({ ok: false, field: "room:2", why: "bad" });
  });
  it("плашка (общая одна, комнат нет): число уходит, пусто — нечего слать", () => {
    expect(buildAnswer({ rooms: [] }, vals("52"))).toEqual({ ok: true, body: { total: 52, rooms: [] } });
    expect(buildAnswer({ rooms: [] }, vals(""))).toEqual({ ok: true, body: "skip" });
    expect(typeof AreasPlate).toBe("function");
  });
});

describe("отказы ручки и показ вопроса", () => {
  it("check_figures с doubt — «проверьте цифры»; 422 — число не принято; прочее — код", () => {
    const doubt = { why: "sum_gt_total", rooms: [1, 2] };
    expect(failOf(409, { error: "check_figures", doubt })).toEqual({ kind: "doubt", doubt });
    expect(failOf(422, { error: "out_of_range" })).toMatchObject({ kind: "field" });
    expect(failOf(409, { error: "busy" })).toEqual({ kind: "other", code: "busy" });
    expect(failOf(403, {})).toEqual({ kind: "other", code: "error" });
  });
  it("вопрос открыт: есть, не отвечен, ключ правки на месте", () => {
    expect(askOpen({ ask: ASK }, K)).toBe(true);
    expect(askOpen({ ask: ASK }, null)).toBe(false);
    expect(askOpen({ ask: ASK }, "bad")).toBe(false);
    expect(askOpen({ ask: { ...ASK, answered: "skipped" } }, K)).toBe(false);
    expect(askOpen({ ask: { ...ASK, answered: "sent" } }, K)).toBe(false);
    expect(askOpen({ ask: null }, K)).toBe(false);
  });
});

describe("контракты", () => {
  it("тело ответа человека: все поля необязательные, пределы схемы", () => {
    const base = { k: K, request_id: "req-00000001" };
    expect(trialAreasIn.safeParse({ ...base, skip: true }).success).toBe(true);
    expect(trialAreasIn.safeParse({ ...base, total: 45, rooms: [{ n: 1, m2: 9 }], force: true }).success).toBe(true);
    expect(trialAreasIn.safeParse({ ...base, total: null }).success).toBe(true);
    expect(trialAreasIn.safeParse({ ...base, rooms: Array.from({ length: 25 }, (_, i) => ({ n: i + 1, m2: 9 })) }).success).toBe(false);
    expect(trialAreasIn.safeParse({ ...base, total: Number.NaN }).success).toBe(false);
    expect(trialAreasIn.safeParse({ ...base, k: "short" }).success).toBe(false);
  });
  it("вопрос воркера: экраны check/rooms/total; «none» на сайт не приходит", () => {
    const doc = { v: 1, screen: "rooms", rooms: [{ n: 1, name: "Кухня", x: 294, y: 313, areaM2: null }], found: 0, figures: 0, named: 1, cyr: true };
    expect(trialAskDoc.safeParse(doc).success).toBe(true);
    expect(trialAskDoc.safeParse({ ...doc, screen: "none" }).success).toBe(false);
    expect(trialAskDoc.safeParse({ ...doc, rooms: [{ ...doc.rooms[0], name: "" }] }).success).toBe(false);
    const lease = { id: ID, attempt: 1, leaseToken: "t".repeat(24) };
    expect(trialAskIn.safeParse({ ...lease, ask: doc, sheet: "AAAA" }).success).toBe(true);
    expect(trialAskIn.safeParse({ ...lease, ask: doc, sheet: "не base64!" }).success).toBe(false);
  });
  it("вид задания: без вопроса — null; источник площади «со слов человека» отдельно", () => {
    const v = trialJobView.parse({ id: "x", status: "done", stage: "done", stages: [], createdAt: "t", finishedAt: null, elapsedSec: 1,
      queueAhead: null, workerAlive: true, errorCode: null, resultVersion: 1, bundleVersion: 1 });
    expect(v.ask).toBeNull();
  });
});

describe("тексты макета", () => {
  it("RU — дословно из макета владельца (TG 3980/3985)", () => {
    const t = TEXT.ru.areas;
    expect(t.roomsTitle).toBe("Впишите площади комнат");
    expect(t.checkTitle).toBe("Проверьте и допишите площади");
    expect(t.totalTitle).toBe("Укажите общую площадь");
    expect(t.roomsLead).toBe("Мы нашли комнаты на плане, но площадей на нём нет. Впишите, какие знаете, или хотя бы общую.");
    expect(t.checkLead(2, 6)).toBe("На плане нашли 2 площади из 6 — они уже подставлены. Поправьте, если не так, и впишите остальные, какие знаете.");
    expect(t.checkLead(1, 4)).toContain("нашли 1 площадь из 4");
    expect(t.checkLead(5, 8)).toContain("нашли 5 площадей из 8");
    expect(t.totalLead).toBe("На плане нет ни площадей, ни названий комнат. Общая площадь квартиры поможет проверить размеры.");
    expect(t.noteRooms).toBe("Все поля необязательные. Результат не ждёт ваших ответов.");
    expect(t.noteTotal).toBe("Поле необязательное. Результат не ждёт вашего ответа.");
    expect(t.plateTitle).toBe("Размеры не подтверждены");
    expect(t.plateText).toBe("На плане нет площадей, и вы их не указали. Впишите общую площадь — уточним.");
    expect([t.next, t.skip, t.plateSend, t.pill, t.cap]).toEqual(["Продолжить", "Пропустить", "Уточнить", "План уже читается", "Номера — как в списке"]);
  });
  it("EN — те же ключи и «пропустить» всегда есть; пустых строк нет", () => {
    const keys = (o: object) => Object.keys(o).sort();
    expect(keys(TEXT.en.areas)).toEqual(keys(TEXT.ru.areas));
    for (const lang of ["ru", "en"] as const) {
      for (const [k, v] of Object.entries(TEXT[lang].areas)) if (typeof v === "string") expect(v.trim(), `${lang}.${k}`).not.toBe("");
      expect(TEXT[lang].areas.skip.length).toBeGreaterThan(0);
    }
  });
});

describe("файлы вопроса в папке задания", () => {
  const DIR = path.join(process.cwd(), ".vitest", `trial-ask-${process.pid}`);
  afterAll(async () => { await fs.rm(DIR, { recursive: true, force: true }); });
  const doc = { v: 1 as const, screen: "rooms" as const, rooms: [{ n: 1, name: "Кухня", x: 294, y: 313, areaM2: null }], found: 0, figures: 0, named: 1, cyr: true };
  it("первый вопрос остаётся, повтор воркера — «уже есть»; лист читается", async () => {
    expect(await readAsk(DIR, ID)).toBeNull();
    expect(await putAsk(DIR, ID, doc, Buffer.from("jpg-bytes").toString("base64"))).toBe(true);
    expect(await putAsk(DIR, ID, { ...doc, screen: "total", rooms: [] })).toBe(false);
    const got = await readAsk(DIR, ID);
    expect(got?.doc.screen).toBe("rooms");
    expect(got?.sheet).toBe(true);
    expect((await readAskSheet(DIR, ID))?.toString()).toBe("jpg-bytes");
  });
  it("состояние ответа: нет → пропустил → отправил; чужой id и подмена имени не читаются", async () => {
    expect(await readAreasState(DIR, ID)).toBeNull();
    await writeAreasState(DIR, ID, "skipped");
    expect(await readAreasState(DIR, ID)).toBe("skipped");
    await writeAreasState(DIR, ID, "sent");
    expect(await readAreasState(DIR, ID)).toBe("sent");
    expect(await readAsk(DIR, "../etc")).toBeNull();
    expect(await readAskSheet(DIR, "B".repeat(22))).toBeNull();
  });
  it("битый ask.json — как будто вопроса нет", async () => {
    const id = "C".repeat(22);
    await fs.mkdir(path.join(DIR, id), { recursive: true });
    await fs.writeFile(path.join(DIR, id, "ask.json"), "{oops");
    expect(await readAsk(DIR, id)).toBeNull();
    await fs.writeFile(path.join(DIR, id, "ask.json"), JSON.stringify({ v: 1, screen: "none", rooms: [] }));
    expect(await readAsk(DIR, id)).toBeNull();
  });
});
