import { afterEach, describe, expect, it } from "vitest";

import { chitat } from "../../tools/etazhi-stranica/inject-pokaz";
import SLOY from "@/tools/etazhi-stranica/pokaz-sloy.json";
import { tourFotoStatus, type FotoStatus } from "@/lib/trial/foto-status";

// Z87-n3 шаг 4 (директор 28.12): «готово N из M», причина «фото комнаты нет» человеческим языком и предметы без модели. Канал: воркер → файл рядом с заказом на DEV →
// сервис кадров (`GET /render/cycles/tour-status`) → сервер тура (`/photos` → `status`) → страница (`FOTO_ST`) → оболочка (`foto_status`).
const ID = "iJpFaHxDc7Oxa80As_HGBw";
const OK: FotoStatus = {
  total: 3, ready: 1,
  rooms: [
    { room: "living", state: "ready", code: "", ru: "", en: "", no_model: ["Торшер"] },
    { room: "bathroom-1", state: "refused", code: "camera_near_furniture", ru: "Фото этой комнаты пока нет: камера оказалась бы вплотную к мебели.", en: "No photo of this room yet.", no_model: [] },
    { room: "kitchen", state: "waiting", code: "", ru: "", en: "", no_model: [] },
  ],
};

describe("сервер тура берёт статус комнат у сервиса кадров", () => {
  const old = process.env.INTERNAL_API_TOKEN;
  afterEach(() => { if (old === undefined) delete process.env.INTERNAL_API_TOKEN; else process.env.INTERNAL_API_TOKEN = old; });
  const otvet = (body: unknown, ok = true) => async () => ({ ok, json: async () => body });

  it("с ключом и верным otvetом — статус как есть; идёт внутренний ключ и номер тура", async () => {
    process.env.INTERNAL_API_TOKEN = "k";
    let url = "", hdr: Record<string, string> = {};
    const r = await tourFotoStatus(ID, async (u, init) => { url = u; hdr = init.headers; return { ok: true, json: async () => OK }; });
    expect(r).toEqual(OK);
    expect(url).toContain(`/render/cycles/tour-status?trial=${ID}`);
    expect(hdr["x-internal-token"]).toBe("k");
  });

  it("нет ключа, чужой номер, сбой сети, не-200, otvet не по форме, пустой статус — null (страница как раньше)", async () => {
    delete process.env.INTERNAL_API_TOKEN;
    expect(await tourFotoStatus(ID, otvet(OK))).toBeNull();
    process.env.INTERNAL_API_TOKEN = "k";
    expect(await tourFotoStatus("../x", otvet(OK))).toBeNull();
    expect(await tourFotoStatus(ID, async () => { throw new Error("net"); })).toBeNull();
    expect(await tourFotoStatus(ID, otvet(OK, false))).toBeNull();
    expect(await tourFotoStatus(ID, otvet({ total: "много" }))).toBeNull();
    expect(await tourFotoStatus(ID, otvet({ total: 0, ready: 0, rooms: [] }))).toBeNull();
    expect(await tourFotoStatus(ID, otvet({ ...OK, rooms: [{ ...OK.rooms[1], code: "Bad Code!" }] }))).toBeNull();
  });
});

const c = chitat();

describe("оболочка пишет статус комнаты строкой хода", () => {
  function stend(st: unknown, komnata: string, opts: { lang?: string; zhdem?: boolean } = {}) {
    const slovar = JSON.parse(c.i18n) as Record<string, Record<string, string>>;
    const lang = opts.lang ?? "ru";
    const a = c.skript.indexOf("const fotoSost"), b = c.skript.indexOf("\n}\n", c.skript.indexOf("function snimokUi()")) + 3;
    const els: Record<string, { hidden: boolean; textContent: string; dataset: Record<string, string> }> = {};
    const $ = (id: string) => (els[id] ??= { hidden: true, textContent: "", dataset: {} });
    const S = { tab: "interyer", lang };
    const komn = { id: komnata, predmety: [{ msid: "a" }], foto_mozhno: true };
    const f = new Function("PROD", "D", "K", "S", "$", "room", "items", "t", "fotos", "menyali", "Sh", "podskazkaSnimka",
      `${c.skript.slice(a, b)}\nreturn {snimokUi};`)(
      true, { komnaty: [komn] }, { foto_zhdem: !!opts.zhdem, foto_status: st }, S, $, () => komn, (r: { predmety?: unknown[] }) => r.predmety || [], (k: string) => slovar[lang]![k], () => [], {}, { layout() {} }, () => {},
    ) as { snimokUi: () => void };
    f.snimokUi();
    return $("snimok");
  }

  it("комната, где фото не будет: причина словами и пометка «ошибка»; на английском — английский текст", () => {
    const ru = stend(OK, "bathroom-1");
    expect(ru.hidden).toBe(false);
    expect(ru.textContent).toBe(OK.rooms[1]!.ru);
    expect(ru.dataset.st).toBe("oshibka");
    expect(stend(OK, "bathroom-1", { lang: "en" }).textContent).toBe("No photo of this room yet.");
  });

  it("комната ждёт кадров: «Фото готовится… Готово 1 из 3.» (даже при общем «фото готовится»)", () => {
    for (const zhdem of [false, true]) {
      const o = stend(OK, "kitchen", { zhdem });
      expect(o.hidden).toBe(false);
      expect(o.textContent).toBe("Готовим фотографии. Готово 1 из 3.");
      expect(o.dataset.st).toBe("hod");
    }
  });

  it("комната с кадром, но предметы без модели: «Готово 1 из 3. Без модели, на фото их нет: Торшер.»", () => {
    expect(stend(OK, "living").textContent).toBe("Готово 1 из 3. Без модели, на фото их нет: Торшер.");
    expect(stend(OK, "living", { lang: "en" }).textContent).toBe("1 of 3 ready. No 3D model, not in the photo: Торшер.");
  });

  it("статуса нет или комнаты в нём нет — строка как раньше (ничего, либо общее «Фото готовится…»)", () => {
    expect(stend(null, "living").hidden).toBe(true);
    expect(stend({ total: 1, ready: 0, rooms: [] }, "living").hidden).toBe(true);
    expect(stend(null, "living", { zhdem: true }).textContent).toBe("Готовим фотографии.");
    expect(stend({ ...OK, rooms: [{ ...OK.rooms[0]!, no_model: [] }] }, "living").hidden).toBe(true);
  });

  it("страница шлёт статус оболочке, слой пересобран", () => {
    expect(c.vid).toContain("foto_status: typeof FOTO_ST === 'object' && FOTO_ST ? FOTO_ST : null");
    expect(SLOY.vid).toContain("foto_status: typeof FOTO_ST === 'object' && FOTO_ST ? FOTO_ST : null");
    expect(SLOY.skript).toContain("function fotoStatusTekst(");
    const i = JSON.parse(SLOY.i18n) as Record<string, Record<string, string>>;
    for (const l of ["ru", "en"]) for (const k of ["fotoNizM", "bezmodeli"]) expect(i[l]![k], `${l}.${k}`).toBeTruthy();
  });
});
