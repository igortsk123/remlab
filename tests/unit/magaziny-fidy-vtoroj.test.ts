import fs from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { fidyOtvet, magaziniOtvet, snimokMagaziny } from "@/contracts/magaziny";
import { handleFidy, handleMagaziny } from "@/lib/admin/magaziny/handlers";
import { buildFid, buildMagaziny } from "@/lib/admin/magaziny/view";
import { resetSnapshotCache } from "@/lib/admin/magaziny/snimok";

// Z177-n59л п.2: число фидов и строка «Второй фид: не подключён» (divan.ru — один фид за всю историю); источник фида из списка c3.

const FIX = path.join(process.cwd(), "tests/fixtures/magaziny");
const NOW = Date.parse("2026-12-29T17:00:00Z");
const snimok = () => snimokMagaziny.parse(JSON.parse(fs.readFileSync(path.join(FIX, "magaziny.json"), "utf8")));
const get = (u: string) => new Request(`https://x.test${u}`);

describe("второй фид", () => {
  it("один фид — fidov 1 и «второй не подключён» в списке магазинов и в ответе по фидам", async () => {
    resetSnapshotCache();
    const d = { isAdmin: async () => true, dir: FIX, now: NOW };
    const mag = magaziniOtvet.parse(await (await handleMagaziny(get("/"), d)).json());
    expect(mag.magaziny.length).toBeGreaterThan(0);
    for (const m of mag.magaziny) expect([m.domain, m.fidov, m.vtoroj_fid_ne_podklyuchen]).toEqual([m.domain, 1, true]);
    const f = fidyOtvet.parse(await (await handleFidy(get("/"), "112923", d)).json());
    expect(f).toMatchObject({ fidov: 1, vtoroj_fid_ne_podklyuchen: true });
    expect(f.fidy).toHaveLength(1);
  });

  it("два фида — признак снимается (второй подключён)", () => {
    const s = snimok();
    s.magaziny[0]!.fidov = 2;
    const mag = buildMagaziny(s, NOW);
    const m0 = mag.magaziny.find((m) => m.id === s.magaziny[0]!.mid)!;
    expect(m0).toMatchObject({ fidov: 2, vtoroj_fid_ne_podklyuchen: false });
    expect(mag.magaziny.filter((m) => m.vtoroj_fid_ne_podklyuchen).length).toBe(mag.magaziny.length - 1);
  });

  it("источник фида из списка c3; адрес файла (с ключом) наружу не уходит; нет списка — null", () => {
    const s = snimok();
    const m = s.magaziny[0]!;
    expect(buildFid(m, [], s).istochnik).toBeNull();
    m.fidy_spisok = [{ fid: "1b9f77d20e", istochnik: "Гдеслон", adres: "https://export.example/uploads/СЕКРЕТ.xml.zip" }];
    const fid = buildFid(m, [], s);
    expect(fid.istochnik).toBe("Гдеслон");
    expect(fid.url).toBeNull();
    expect(JSON.stringify(fid)).not.toContain("СЕКРЕТ");
  });
});
