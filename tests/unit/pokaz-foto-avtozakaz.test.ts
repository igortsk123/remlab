import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

import SLOY from "@/tools/etazhi-stranica/pokaz-sloy.json";

// Z87 (25.12, живая проба тура): готовые кадры автозаказа (страница нашла их в кэше рендера) должны попасть во вкладку «Фото» оболочки, а с ними и «Обновить».
// Раньше `dannye()` слал `vidy: {foto: []}`, оболочка видела «Фото этой комнаты ещё нет», хотя `check` возвращал `cached:true` и два кадра.
const vid = readFileSync("tools/etazhi-stranica/pokaz-vid.js", "utf8");

type Kadr = { vid: string; url?: string; camera?: string; quality?: string; ts?: number; svc?: boolean; orphan?: boolean };
function fotoKomnat(shots: Kadr[], varianty: { id: string }[], komnaty: { id: string }[]) {
  const a = vid.indexOf("function fotoKomnat("), b = vid.indexOf("function dannye()");
  expect(a).toBeGreaterThan(-1);
  expect(b).toBeGreaterThan(a);
  const f = new Function("shots", "isPhotoShot", "variantOf", "document",
    `${vid.slice(a, b)}\nreturn fotoKomnat;`)(
    shots, (x: Kadr) => x.quality === "render" || x.quality === "realistic", (id: string) => varianty.findIndex((v) => v.id === "v-" + id), { baseURI: "https://remont-lab.online/try/abc/tour/" },
  ) as (vs: { id: string }[], k: { id: string }[]) => { komnata: string; src: string }[];
  return f(varianty, komnaty);
}

const vs = [{ id: "v-living" }, { id: "v-bedroom-1" }];
const kom = [{ id: "living" }, { id: "bedroom-1" }, { id: "kitchen-1" }];

describe("страница тура → оболочка: готовые кадры комнаты во вкладку «Фото»", () => {
  it("автозаказ нашёл два кадра гостиной — оба уходят оболочке с абсолютным адресом, по порядку C1, C2", () => {
    const r = fotoKomnat(
      [
        { vid: "v-living", url: "/api/render/cycles/frame/k1/C2.jpg", camera: "C2", quality: "render", ts: 5 },
        { vid: "v-living", url: "/api/render/cycles/frame/k1/C1.jpg", camera: "C1", quality: "render", ts: 5 },
      ],
      vs, kom,
    );
    expect(r).toEqual([
      { komnata: "living", src: "https://remont-lab.online/api/render/cycles/frame/k1/C1.jpg" },
      { komnata: "living", src: "https://remont-lab.online/api/render/cycles/frame/k1/C2.jpg" },
    ]);
  });

  it("у комнат без кадров и без варианта (кухня без моделей) ничего нет; чужие и служебные кадры не берём", () => {
    const r = fotoKomnat(
      [
        { vid: "v-bedroom-1", url: "/x/C1.jpg", camera: "C1", quality: "render", ts: 1, svc: true },
        { vid: "v-bedroom-1", url: "/y/C1.jpg", camera: "C1", quality: "render", ts: 1, orphan: true },
        { vid: "v-bedroom-1", camera: "C1", quality: "render", ts: 1 },
        { vid: "v-bedroom-1", url: "/z/C1.jpg", camera: "C1", quality: "nejro", ts: 1 },
      ],
      vs, kom,
    );
    expect(r).toEqual([]);
  });

  it("после новой съёмки — только она (последняя пачка); старая не смешивается", () => {
    const r = fotoKomnat(
      [
        { vid: "v-living", url: "/stary/C1.jpg", camera: "C1", quality: "render", ts: 1 },
        { vid: "v-living", url: "/stary/C2.jpg", camera: "C2", quality: "render", ts: 1 },
        { vid: "v-living", url: "/novyj/C1.jpg", camera: "C1", quality: "render", ts: 9 },
        { vid: "v-living", url: "/novyj/C2.jpg", camera: "C2", quality: "render", ts: 9 },
      ],
      vs, kom,
    );
    expect(r.map((x) => x.src.replace("https://remont-lab.online", ""))).toEqual(["/novyj/C1.jpg", "/novyj/C2.jpg"]);
  });

  it("страница шлёт кадры в `dannye()`, а не пустой список; боевой слой pokaz-sloy.json пересобран", () => {
    expect(vid).toContain("vidy: {foto: fotoKomnat(vs, komnaty)}");
    expect(vid).not.toContain("vidy: {foto: []}");
    expect(SLOY.vid).toContain("function fotoKomnat(");
    expect(SLOY.vid).toContain("vidy: {foto: fotoKomnat(vs, komnaty)}");
  });
});
