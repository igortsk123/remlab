import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { LK_ITEMS, lkItemsFor } from "@/components/lk/menu";
import { permsOf, type ActorLite } from "@/lib/access/roles";

// Z177 зона Б, Б1: меню кабинета строится по правам (`permsOf`), а не по роли; страницы закрыты теми же правами.
// Матрица — таблица прав зоны А (kontrakt-A § 3) × пункты меню (kontrakt-b § 2).

const A = (role: ActorLite["role"], extra: Partial<ActorLite> = {}): ActorLite => ({ role, staffId: 7, canTry: false, canApi: false, ...extra });
const names = (a: ActorLite) => lkItemsFor(permsOf(a), a.readOnly === true).map((i) => i.label);
const ALL = LK_ITEMS.map((i) => i.label);

describe("меню кабинета по ролям", () => {
  it("администратор компании — все пункты", () => expect(names(A("admin"))).toEqual(ALL));
  it("бухгалтер — финансы, задания (чтение), документация; без «Ключей» и «Компании»", () =>
    expect(names(A("accountant"))).toEqual(["Задания", "Лимит", "История", "Отчёт", "Подписка", "Инструкция для программиста"]));
  it("агент без флагов — только свои «Задания»", () => expect(names(A("agent"))).toEqual(["Задания"]));
  it("агент с /try — те же «Задания» (загрузка — на самом /try)", () => expect(names(A("agent", { canTry: true }))).toEqual(["Задания"]));
  it("агент с API — «Задания» и «Инструкция для программиста»; денег, ключей компании и сотрудников нет", () =>
    expect(names(A("agent", { canApi: true }))).toEqual(["Задания", "Инструкция для программиста"]));
  it("остановленная компания — только чтение готового: «Задания», «Лимит», «История», «Отчёт», «Подписка» (администратор и бухгалтер; Б5, контракт п.8)", () => {
    expect(names(A("admin", { readOnly: true }))).toEqual(["Задания", "Лимит", "История", "Отчёт", "Подписка"]);
    expect(names(A("accountant", { readOnly: true }))).toEqual(["Задания", "Лимит", "История", "Отчёт", "Подписка"]);
  });
  it("остановленной компании не видны «Ключи», «Компания», «Инструкция для программиста» (правки и ключи)", () => {
    for (const r of ["admin", "accountant"] as const) {
      const n = names(A(r, { readOnly: true }));
      for (const x of ["Подключение сайта", "Компания", "Инструкция для программиста"]) expect(n, `${r}: ${x}`).not.toContain(x);
    }
  });
  it("остановленная компания: у агента без права на отчёт — только «Задания»", () => expect(names(A("agent", { canTry: true, readOnly: true }))).toEqual(["Задания"]));
  it("права не переданы — пунктов нет (закрыто по умолчанию)", () => expect(lkItemsFor([])).toEqual([]));
});

describe("страницы кабинета закрыты теми же правами", () => {
  const page = (d: string) => readFileSync(`app/lk/(kabinet)/${d}/page.tsx`, "utf8");
  const need = (d: string) => {
    const m = page(d).match(/requireLkPerm\((\[[^\]]*\])/);
    return m ? (JSON.parse(m[1]!.replace(/'/g, '"')) as string[]) : null;
  };
  it("у каждого пункта меню страница просит ровно те права, что и пункт", () => {
    for (const it of LK_ITEMS) {
      const d = it.href.replace("/lk/", "");
      if (d === "dokumentaciya") continue;   // вне группы: своя проверка docs.view, см. ниже
      expect(need(d), `${it.href}: страница не вызывает requireLkPerm`).toEqual([...(it.need ?? [])]);
    }
  });
  it("«Инструкция для программиста» — вне группы, проверяет docs.view и ставит каркас с правами", () => {
    const t = readFileSync("app/lk/dokumentaciya/page.tsx", "utf8");
    expect(t).toContain('perms.includes("docs.view")');
    expect(t).toContain("perms }");
  });
  it("читающие страницы открыты остановленной компании ровно у пунктов readOnlyOk", () => {
    for (const it of LK_ITEMS) {
      const d = it.href.replace("/lk/", "");
      if (d === "dokumentaciya") continue;
      expect(page(d).includes("readStopped: true"), it.href).toBe(it.readOnlyOk === true);
    }
  });
  it("Б5: «Лимит» и «Подписка» получают признак остановки и не рисуют «Пополнить»/«Изменить»/«Отменить» (остановленная компания только читает)", () => {
    const lim = readFileSync("components/lk/LimitView.tsx", "utf8");
    const pod = readFileSync("components/lk/PodpiskaView.tsx", "utf8");
    expect(page("limit")).toContain("readOnly={p.stopped}");
    expect(page("podpiska")).toContain("readOnly={p.stopped}");
    expect(lim).toContain("readOnly ? undefined : open");              // кнопка «Пополнить» в шапке
    expect(lim).toContain("{!readOnly && (");                          // тарифы, мобильная «Пополнить», окно счёта
    expect(lim).toMatch(/readOnly \? <p[^>]*lk-readonly[\s\S]*: <Banner/);   // вместо баннера с «Пополнить» — пояснение
    expect(pod).toContain("{!readOnly && <div");                       // «Изменить» и «Отменить подписку»
    expect(pod).toContain("!live && !editing && !readOnly");           // форма новой подписки
  });
});
