import { createHash } from "node:crypto";
import path from "node:path";
import React, { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { FOTO_STENDA_RE, mapTovar, previewOf } from "@/lib/admin/magaziny/view";
import type { SnimokTovar } from "@/contracts/magaziny";
import { readTovary } from "@/lib/admin/magaziny/snimok";

// Z177-q34: фото товаров в списке «Каталог → магазин» на тест-стенде. Шаг foto (stend_katalog_srez2/3 → stend_lab_dannye) кладёт копию фото в /test/mesh-audit/foto/<sha1 адреса>.<тип>
// и пишет этот путь в поле `foto` товара. Раньше `previewOf` пропускал только https://…, путь стенда превращался в «нет картинки» и экран оставался с серой надписью «фото».
// Здесь: путь стенда доходит до картинки; всё остальное, что не https и не наш строгий путь, по-прежнему без картинки.
(globalThis as { React?: unknown }).React = React;   // vitest собирает .tsx классическим JSX
const { Thumb } = await import("@/components/admin/magaziny/ProductsList");

const sha1 = (s: string) => createHash("sha1").update(s).digest("hex");
const tv = (foto: string | null) => ({ foto }) as unknown as SnimokTovar;
const HEX = sha1("https://cdn.example/a.jpg");

describe("превью товара: копия фото на стенде", () => {
  it("путь стенда /test/mesh-audit/foto/<40 hex>.<jpg|png|webp|gif> — как есть, для каждого типа", () => {
    for (const ext of ["jpg", "png", "webp", "gif"]) expect(previewOf(tv(`/test/mesh-audit/foto/${HEX}.${ext}`))).toBe(`/test/mesh-audit/foto/${HEX}.${ext}`);
  });

  it("пробелы по краям срезаются, как у обычного адреса", () => {
    expect(previewOf(tv(`  /test/mesh-audit/foto/${HEX}.png \n`))).toBe(`/test/mesh-audit/foto/${HEX}.png`);
  });

  it("не наш путь — без картинки: другая папка, обход вверх, лишний хвост, не тот хэш, не тот тип, чужое слово", () => {
    const bad = [
      `/test/mesh-audit/posters/${HEX}.jpg`, `/test/mesh-audit/foto/../posters/${HEX}.jpg`, `/test/mesh-audit/foto/${HEX}.jpg?x=1`, `/test/mesh-audit/foto/${HEX}.jpg#a`,
      `/test/mesh-audit/foto/${HEX.slice(1)}.jpg`, `/test/mesh-audit/foto/${HEX}0.jpg`, `/test/mesh-audit/foto/${HEX.toUpperCase()}.jpg`, `/test/mesh-audit/foto/${HEX}.svg`,
      `/test/mesh-audit/foto/${HEX}.jpg/x`, `/test/mesh-audit/foto/sub/${HEX}.jpg`, `test/mesh-audit/foto/${HEX}.jpg`, `/etc/passwd`, `/foto.jpg`, `javascript:alert(1)`,
      `/test/mesh-audit/foto/${HEX}.jpg\n/x`, `x/test/mesh-audit/foto/${HEX}.jpg`, `../test/mesh-audit/foto/${HEX}.jpg`, `/..//test/mesh-audit/foto/${HEX}.jpg`,
    ];
    for (const u of bad) expect(previewOf(tv(u)), u).toBeNull();
  });

  it("прежнее не сломано: https — как есть, //cdn → https, http, пусто и null — нет картинки", () => {
    expect(previewOf(tv("https://cdn.example/a.jpg"))).toBe("https://cdn.example/a.jpg");
    expect(previewOf(tv("//cdn.example/a.jpg"))).toBe("https://cdn.example/a.jpg");
    expect(previewOf(tv("http://cdn.example/a.jpg"))).toBe("http://cdn.example/a.jpg");
    expect(previewOf(tv(""))).toBeNull();
    expect(previewOf(tv("   "))).toBeNull();
    expect(previewOf(tv(null))).toBeNull();
  });

  it("регулярка одна: экспортируется и не пускает ничего, кроме строгого пути", () => {
    expect(FOTO_STENDA_RE.test(`/test/mesh-audit/foto/${HEX}.jpg`)).toBe(true);
    expect(FOTO_STENDA_RE.test(`/test/mesh-audit/foto/${HEX}.jpg `)).toBe(false);
  });

  it("товар из снимка с путём стенда: превью доходит до ответа (mapTovar), у остальных без изменений", async () => {
    const f = await readTovary(900001, path.join(process.cwd(), "tests/fixtures/magaziny"));   // настоящий разбор снимка, как в ручке
    const put = `/test/mesh-audit/foto/${HEX}.webp`;
    const a = mapTovar({ ...f!.tovary[0]!, foto: put });
    const b = mapTovar(f!.tovary[0]!);
    expect(a.preview).toBe(put);
    expect(b.preview).toBe("https://imgng.example/80412311/big.jpg");
    expect({ ...a, preview: null }).toEqual({ ...b, preview: null });
  });
});

describe("экран: миниатюра вместо серой надписи", () => {
  it("с путём стенда рисуется <img> с этим адресом на своём хосте (CSP img-src 'self'), надписи «фото» нет", () => {
    const html = renderToStaticMarkup(createElement(Thumb, { src: previewOf(tv(`/test/mesh-audit/foto/${HEX}.jpg`)) }));
    expect(html).toContain(`<img src="/test/mesh-audit/foto/${HEX}.jpg"`);
    expect(html).not.toContain(">фото<");
  });

  it("нет картинки — по-прежнему серая заглушка «фото», без <img>", () => {
    const html = renderToStaticMarkup(createElement(Thumb, { src: previewOf(tv("/etc/passwd")) }));
    expect(html).toContain(">фото<");
    expect(html).not.toContain("<img");
  });
});
