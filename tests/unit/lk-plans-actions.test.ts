// Z177-Б Б2: «Задания» — «Автор», «Канал», кнопки строки по правам (контракт Б § 3), старое задание (legacy) — редактор только администратору.
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { permsOf, type ActorLite } from "@/lib/access/roles";
import { authorText, canUploadHere, channelText, editorHref, rowActions, showWho } from "@/lib/lk/plans-view";

const actor = (role: ActorLite["role"], extra: Partial<ActorLite> = {}): ActorLite => ({ role, staffId: 7, canTry: true, canApi: false, readOnly: false, ...extra });
const admin = permsOf(actor("admin"));
const accountant = permsOf(actor("accountant"));
const agent = permsOf(actor("agent"));
const done = { status: "done" as const, canExtend: true, canRevoke: true };

describe("Задания: кнопки строки по правам", () => {
  it("администратор: редактор, подпись, продлить, снять", () => {
    expect(rowActions(admin, done, false)).toEqual({ editor: true, label: true, extend: true, revoke: true });
  });
  it("бухгалтер: ни одной кнопки действий (видит список)", () => {
    expect(rowActions(accountant, done, false)).toEqual({ editor: false, label: false, extend: false, revoke: false });
    expect(showWho(accountant)).toBe(true);
  });
  it("агент: редактор и подпись своего, но не продлить и не снять; «Автор/Канал» ему не нужны (только свои)", () => {
    expect(rowActions(agent, done, false)).toEqual({ editor: true, label: true, extend: false, revoke: false });
    expect(showWho(agent)).toBe(false);
  });
  it("редактор — только у готового задания", () => {
    for (const status of ["running", "queued", "failed", "expired", "revoked"] as const) {
      expect(rowActions(admin, { ...done, status, canExtend: false, canRevoke: false }, false).editor).toBe(false);
    }
  });
  it("legacy: редактор открывает администратор компании; агенту и бухгалтеру — нет", () => {
    expect(rowActions(admin, { ...done, legacy: true }, false).editor).toBe(true);
    expect(rowActions(agent, { ...done, legacy: true }, false).editor).toBe(false);
    expect(rowActions(accountant, { ...done, legacy: true }, false).editor).toBe(false);
  });
  it("остановленная компания: только чтение — ни редактора, ни подписи; продлить/снять решает сервер (canExtend/canRevoke = false)", () => {
    expect(rowActions(admin, { ...done, canExtend: false, canRevoke: false }, true)).toEqual({ editor: false, label: false, extend: false, revoke: false });
  });
  it("состояние с сервера не обходится правом: canExtend=false — кнопки нет и у администратора", () => {
    expect(rowActions(admin, { ...done, canExtend: false, canRevoke: false }, false)).toMatchObject({ extend: false, revoke: false });
  });
  it("«Загрузить планировку»: по праву plans.create.lk; агент без /try — нет; остановленная — нет", () => {
    expect(canUploadHere(admin, false)).toBe(true);
    expect(canUploadHere(admin, true)).toBe(false);
    expect(canUploadHere(accountant, false)).toBe(false);
    expect(canUploadHere(agent, false)).toBe(true);
    expect(canUploadHere(permsOf(actor("agent", { canTry: false, canApi: true })), false)).toBe(false);
  });
});

describe("Задания: «Автор» и «Канал»", () => {
  it("имя сотрудника; без имени — по каналу; старое задание — null (прочерк)", () => {
    expect(authorText({ authorName: "Иван Агентов", channel: "lk" })).toBe("Иван Агентов");
    expect(authorText({ authorName: null, channel: "api" })).toBe("Ключ компании");
    expect(authorText({ authorName: null, channel: "try" })).toBe("Посетитель сайта");
    expect(authorText({ authorName: null, channel: "public" })).toBe("Посетитель сайта");
    expect(authorText({})).toBeNull();
    expect(authorText({ authorName: null, channel: null })).toBeNull();
  });
  it("канал словами как в «Все загрузки»", () => {
    expect([channelText("api"), channelText("lk"), channelText("try"), channelText(undefined)]).toEqual(["API", "Кабинет", "Сайт /try", null]);
  });
  it("адрес редактора — /try/<id>/open", () => {
    expect(editorHref("job-ab12")).toBe("/try/job-ab12/open");
  });
});

describe("Задания: проводка", () => {
  it("страница отдаёт экрану права, экран берёт кнопки из rowActions, колонки — по showWho", () => {
    const page = readFileSync("app/lk/(kabinet)/zadaniya/page.tsx", "utf8");
    expect(page).toContain("<PlansView perms={permsOfPartner(partner)} />");
    const view = readFileSync("components/lk/PlansView.tsx", "utf8");
    expect(view).toContain("rowActions(perms, p, data.readOnly)");
    expect(view).toContain("const who = showWho(perms)");
    expect(view).toContain("canUploadHere(perms, data.readOnly)");
    for (const h of ["«Автор»".slice(1, -1), "Канал"]) expect(view).toContain(`label="${h}"`);
  });
});
