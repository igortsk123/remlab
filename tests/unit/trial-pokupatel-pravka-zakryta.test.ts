// Д1-хвост 5: покупательская ссылка (без входа в кабинет, без ключа агента) не получает ручек правки плана. «Изменить расстановку» в оболочке тура — отдельная
// функция показа расстановки мебели (`tools/etazhi-stranica/pokaz-obolochka.js`, на сервер ничего не пишет); ручки правки ПЛАНА — пять серверных, все за `editorGate`.
import { readFileSync } from "node:fs";
import { afterAll, beforeAll, describe, expect, it } from "vitest";

import { editorGate, type EditorGateDeps } from "@/lib/trial/editor-gate";

const ID = "PoKuPaTeLpRaVkA0123456";
const ROUTES = ["room-edit", "opening-edit", "rebuild", "confirm", "dorabotka"] as const;
let saved: string | undefined;
beforeAll(() => { saved = process.env.TRY_LOGIN; process.env.TRY_LOGIN = "1"; });
afterAll(() => { if (saved === undefined) delete process.env.TRY_LOGIN; else process.env.TRY_LOGIN = saved; });

const job = { id: ID, partner_id: "p1", source_channel: "lk", legacy: false } as never;
const noSession: EditorGateDeps = { load: async () => job, staff: async () => null };
const post = (k?: string) => new Request(`https://x.test/api/trial/${ID}/room-edit${k ? `?k=${k}` : ""}`, { method: "POST", headers: { origin: "https://x.test", "content-type": "application/json" }, body: JSON.stringify(k ? { k } : {}) });

describe("ручки правки плана: покупатель без входа", () => {
  it.each(ROUTES)("%s: маршрут проверяет чужой источник и права сотрудника (editorGate) до любого действия", (name) => {
    const src = readFileSync(`app/api/trial/[id]/${name}/route.ts`, "utf8");
    expect(src).toContain("foreignOrigin(req)");
    expect(src).toMatch(/await editorGate\(req, id\)/);
  });
  it("без входа — 401 login_required, и без ключа, и с ключом агента (ключ доказывает ссылку, не человека)", async () => {
    for (const k of [undefined, "K".repeat(22)]) {
      const r = await editorGate(post(k), ID, noSession);
      expect(r?.status, String(k)).toBe(401);
      expect(await r?.json()).toMatchObject({ ok: false, error: "login_required" });
    }
  });
  it("вошедший сотрудник другой компании — 404, бухгалтер — 403, остановленный — 403", async () => {
    const mk = (role: "admin" | "agent" | "accountant", partnerId: string, active = true): EditorGateDeps => ({
      load: async () => job, staff: async () => ({ actor: { partnerId, staffId: 7, role }, active, companyStopped: false }) });
    expect((await editorGate(post(), ID, mk("admin", "p2")))?.status).toBe(404);
    expect((await editorGate(post(), ID, mk("accountant", "p1")))?.status).toBe(403);
    expect((await editorGate(post(), ID, mk("agent", "p1", false)))?.status).toBe(403);
  });
  it("кнопка «Изменить расстановку» — скрыта атрибутом `hidden`, пока на вкладке «Планировка» нечего двигать; на сервер расстановка ничего не шлёт", () => {
    const sh = readFileSync("tools/etazhi-stranica/pokaz-obolochka.js", "utf8");
    expect(sh).toContain("$('mebel').hidden = $('rasst').hidden = !pokaz;");
    const blk = sh.slice(sh.indexOf("function planUi()"), sh.indexOf("$('mebelgalka').onchange"));
    expect(blk).not.toMatch(/fetch\(/);
  });
});
