import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { trialKomnatyDoc } from "@/contracts/trial";
import { etagiLink } from "@/lib/trial/etagi-link";
import { sajtLine } from "@/lib/trial/komnaty-sajt";

// /try: имя файла → ссылка Этажей в поле объявления → воркер находит объявление в наших index.csv (T-try-imya-fajla, TG 2247/2267/2268).
// Без базы: ссылка по имени и её сверка с шаблоном воркера, строка «Взято с сайта», поле `sajt` документа Э2 (ссылка только https).
// Воркер — tests/floorplan/test_try_imya_fajla.py, страница — e2e/trial-imya-fajla.spec.ts.

const DOC = {
  v: 1, title: ["Вот что удалось найти на плане."], cols: ["Комната", "Длина", "Ширина", "Площадь"], note: null, empty: null, rows: [],
  total: { name: "Общая площадь", cell: { v: 87.5, yellow: true, why: "проверьте", src: "listing" }, living: null }, asks: [],
};
const SAJT = { url: "https://voronezh.etagi.com/realty/9786631/", rooms: 3, total: 87.5, living: null, kitchen: 12 };

describe("имя файла → ссылка Этажей и «взято с сайта»", () => {
  it("ссылка по имени `<город>-<номер>`: путь и хвост имени не мешают; иначе — null", () => {
    expect(etagiLink("voronezh-9786631.jpeg")).toBe("https://voronezh.etagi.com/realty/9786631/");
    expect(etagiLink("C:\\Users\\me\\Voronezh-9786631 (1).JPG")).toBe("https://voronezh.etagi.com/realty/9786631/");
    expect(etagiLink("/tmp/krasnodar-12862402.png")).toBe("https://krasnodar.etagi.com/realty/12862402/");
    for (const bad of ["plan.jpeg", "voronezh_9786631.jpeg", "voronezh-978.jpeg", "9786631.jpeg", "IMG-20261129.jpg", "PXL-20261129.png",
      "IMG-20261129-WA0001.jpg", "voronezh-9786631 - копия.jpg", "voronezh-9786631", "воронеж-9786631.jpg", "", null, undefined]) {
      expect(etagiLink(bad)).toBeNull();
    }
  });

  it("сверка с воркером: шаблон ссылки из tools/floorplan/etazhi/rules/s-sajta.json узнаёт нашу ссылку и даёт тот же город и номер", () => {
    const rules = JSON.parse(readFileSync(path.join(process.cwd(), "tools/floorplan/etazhi/rules/s-sajta.json"), "utf8")) as { ssylka_shablon: string };
    const re = new RegExp(rules.ssylka_shablon, "i");
    for (const [name, city, id] of [["voronezh-9786631.jpeg", "voronezh", "9786631"], ["Krasnodar-12862402.png", "krasnodar", "12862402"]] as const) {
      const m = re.exec(`Посмотрите ${etagiLink(name)} — там всё`);
      expect([m?.[1]?.toLowerCase(), m?.[2]]).toEqual([city, id]);
    }
  });

  it("строка: только непустые поля, RU с запятой, EN с точкой, откуда число (характеристики / описание, TG 2357); чисел нет — строки нет", () => {
    expect(sajtLine(SAJT, "ru")).toBe("Взято с сайта Этажей: характеристики — общая 87,5 м², кухня 12 м²");
    expect(sajtLine({ ...SAJT, living: 50.2 }, "en")).toBe("Taken from the Etagi website: listing details — total 87.5 m², living 50.2 m², kitchen 12 m²");
    expect(sajtLine({ ...SAJT, kitchen: 20, opisanie: [{ name: "Кухня", v: 14.4 }] }, "ru"))
      .toBe("Взято с сайта Этажей: характеристики — общая 87,5 м², кухня 20 м²; описание — Кухня 14,4 м²");
    expect(sajtLine({ ...SAJT, total: null, kitchen: null, opisanie: [{ name: "Кухня", v: 14.4 }] }, "en"))
      .toBe("Taken from the Etagi website: description — Кухня 14.4 m²");
    expect(sajtLine({ ...SAJT, total: null, kitchen: null }, "ru")).toBeNull();
    expect(sajtLine({ ...SAJT, total: null, kitchen: null, opisanie: [] }, "ru")).toBeNull();
    expect(sajtLine(null, "ru")).toBeNull();
    expect(sajtLine(undefined, "en")).toBeNull();
  });

  it("клетка Э2: источник «описание» (выше листа) принимается; `sajt.opisanie` — имя и м², не больше 12", () => {
    const cell = { v: 14.4, yellow: true, why: "на плане 10 — проверьте", src: "opisanie" };
    expect(trialKomnatyDoc.parse({ ...DOC, total: { ...DOC.total, cell } }).total.cell.src).toBe("opisanie");
    const opisanie = [{ name: "Кухня", v: 14.4 }];
    expect(trialKomnatyDoc.parse({ ...DOC, sajt: { ...SAJT, opisanie } }).sajt?.opisanie).toEqual(opisanie);
    expect(trialKomnatyDoc.safeParse({ ...DOC, sajt: { ...SAJT, opisanie: Array(13).fill(opisanie[0]) } }).success).toBe(false);
    expect(trialKomnatyDoc.safeParse({ ...DOC, sajt: { ...SAJT, opisanie: [{ name: "", v: 1 }] } }).success).toBe(false);
  });

  it("документ Э2: `sajt` необязателен; ссылка только https, без кавычек и пробелов", () => {
    expect(trialKomnatyDoc.parse(DOC).sajt).toBeUndefined();
    expect(trialKomnatyDoc.parse({ ...DOC, sajt: SAJT }).sajt).toEqual(SAJT);
    expect(trialKomnatyDoc.parse({ ...DOC, sajt: { ...SAJT, url: null } }).sajt?.url).toBeNull();
    for (const url of ["javascript:alert(1)", "http://voronezh.etagi.com/x", "https://a.b/\"onmouseover=x", "https://a b"]) {
      expect(trialKomnatyDoc.safeParse({ ...DOC, sajt: { ...SAJT, url } }).success).toBe(false);
    }
    expect(trialKomnatyDoc.safeParse({ ...DOC, sajt: { ...SAJT, total: -1 } }).success).toBe(false);
  });
});
