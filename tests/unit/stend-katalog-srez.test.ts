// Z177-n93к: выдуманный срез каталога для стенда (`tools/ops/stend_katalog_srez.py`) читается настоящим читателем снимка (`lib/admin/magaziny/snimok.ts`): ни одной битой строки, все состояния, откат только своих файлов.
import { execFileSync } from "node:child_process";
import { mkdtempSync, writeFileSync, existsSync, readdirSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { beforeEach, describe, expect, it } from "vitest";
import { readMagaziny, readTovary, resetSnapshotCache } from "@/lib/admin/magaziny/snimok";

const SCRIPT = path.resolve(__dirname, "../../tools/ops/stend_katalog_srez.py");
const run = (dir: string, mode: string): string => execFileSync("python3", ["-I", "-B", SCRIPT, mode, "--dir", dir], { encoding: "utf8" });

describe("образцовый срез каталога стенда", () => {
  beforeEach(() => resetSnapshotCache());

  it("читается как настоящий снимок: 5 магазинов, ни одной битой строки, все состояния", async () => {
    const dir = path.join(mkdtempSync(path.join(tmpdir(), "srez-")), "dannye");
    run(dir, "--vypolnit");
    const m = await readMagaziny(dir);
    expect(m).not.toBeNull();
    expect(m!.magaziny.map((x) => [x.magazin, x.status])).toEqual([["hoff.ru", "karantin"], ["tvoydom.ru", "ok"], ["divan.ru", "ok"], ["sanok.ru", "ok"], ["h-f-l.ru", "ustarel"]]);
    const pusto = m!.magaziny.find((x) => x.magazin === "h-f-l.ru")!;
    expect(pusto.pusto).toBe(true);
    expect(pusto.aktivnyh).toBe(0);
    const hoff = m!.magaziny[0]!;
    expect(hoff.posledniy_zapusk?.karantin).toBe(true);
    expect((m!.fidy[String(hoff.mid)] ?? []).length).toBe(30);
    const sost = new Set<string>();
    for (const mag of m!.magaziny) {
      const t = await readTovary(mag.mid, dir);
      expect(t, mag.magazin).not.toBeNull();
      expect(t!.bad).toBe(0);
      expect(t!.tovary.length).toBe(mag.tovarov);
      expect(t!.tovary.every((x) => x.name.endsWith("(пример)"))).toBe(true);
      expect(mag.sostoyaniya.model_est).toBe(t!.tovary.filter((x) => x.sostoyanie === "model_est").length);
      expect(mag.v_3d).toBe(t!.tovary.filter((x) => x.v_3d).length);
      if (mag.magazin === "divan.ru") {
        expect(t!.tovary.length).toBe(120);
        expect(mag.fidov).toBe(2);
        expect(t!.tovary[0]!.name).toBe("Диван угловой «Монреаль» (пример)");
        for (const x of t!.tovary) sost.add(x.sostoyanie);
      }
    }
    expect([...sost].sort()).toEqual(["goden_net_modeli", "model_est", "ne_goden", "ne_nuzhna"]);
  });

  it("откат удаляет только свои файлы; чужой файл с тем же именем — отказ записи и не удаляется", () => {
    const dir = path.join(mkdtempSync(path.join(tmpdir(), "srez-")), "dannye");
    run(dir, "--vypolnit");
    writeFileSync(path.join(dir, "tovary-112098.json"), "{}");               // чужой файл (настоящий снимок)
    writeFileSync(path.join(dir, "tovary-990005.json"), "{\"izmenen\":1}");  // наш, но изменённый после нас
    run(dir, "--otkat");
    expect(readdirSync(dir).sort()).toEqual(["tovary-112098.json", "tovary-990005.json"]);
    const dir2 = path.join(mkdtempSync(path.join(tmpdir(), "srez-")), "dannye");
    run(dir2, "--vypolnit");
    run(dir2, "--vypolnit");                                                  // повтор — идемпотентно
    expect(existsSync(path.join(dir2, ".srez-primer.json"))).toBe(true);
  });

  it("чужой magaziny.json не перезаписывается", () => {
    const dir = mkdtempSync(path.join(tmpdir(), "srez-"));
    writeFileSync(path.join(dir, "magaziny.json"), "{\"nastoyashchij\":1}");
    expect(() => run(dir, "--vypolnit")).toThrow();
    expect(() => run(dir, "--proba")).toThrow();
  });
});
