import { mkdirSync, mkdtempSync, readFileSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { beforeAll, describe, expect, it } from "vitest";
import { dorabotkaShow, insideDir, readFoto, readPlanText } from "@/lib/trial/nekorrektnye-files";

// Файлы случая на томе заданий (Z44 К14): пути от папки задания, лист — имя в корне тома; наружу из своей папки не читаем.

const JOB = "J".repeat(22);
const FOTO = "F".repeat(22) + ".jpg";
const FIX = (n: string) => readFileSync(new URL(`../fixtures/z44-nekorrektnye/${n}`, import.meta.url));
let vol = "";
let job = "";

beforeAll(() => {
  vol = mkdtempSync(path.join(tmpdir(), "z44-k14-"));
  job = path.join(vol, JOB);
  mkdirSync(path.join(job, "nekorrektna", "dorabotka-1"), { recursive: true });
  writeFileSync(path.join(job, "nekorrektna", "versiya-0.json"), FIX("plan-do.json"));
  writeFileSync(path.join(job, "nekorrektna", "dorabotka-1", "08-meta.json"), JSON.stringify({ itog: "sboj", prichina: "Нейросеть не ответила" }));
  writeFileSync(path.join(job, "nekorrektna", "dorabotka-1", "07-otchet-sliyaniya.json"), FIX("07-otchet-sliyaniya.json"));
  writeFileSync(path.join(job, "nekorrektna", "dorabotka-1", "03-ramki.json"), FIX("03-ramki.json"));
  writeFileSync(path.join(vol, FOTO), FIX("list.jpg"));
  writeFileSync(path.join(vol, "secret.json"), "{}");
  symlinkSync(path.join(vol, "secret.json"), path.join(job, "nekorrektna", "naruzhu.json"));
});

describe("insideDir", () => {
  it("свой файл — настоящий путь; чужой выход через .. и симлинк — null", async () => {
    expect(await insideDir("nekorrektna/versiya-0.json", job)).toBe(path.join(await import("node:fs/promises").then((f) => f.realpath(job)), "nekorrektna", "versiya-0.json"));
    expect(await insideDir("../secret.json", job)).toBeNull();
    expect(await insideDir("nekorrektna/naruzhu.json", job)).toBeNull();
    expect(await insideDir("/etc/passwd", job)).toBeNull();
  });
  it("нет файла, пусто, нулевой байт, нет папки — null", async () => {
    expect(await insideDir("nekorrektna/net.json", job)).toBeNull();
    expect(await insideDir(null, job)).toBeNull();
    expect(await insideDir("a\0b", job)).toBeNull();
    expect(await insideDir("x", null)).toBeNull();
  });
});

describe("readPlanText / readFoto", () => {
  it("план версии — от папки задания", async () => {
    expect(JSON.parse((await readPlanText(JOB, "nekorrektna/versiya-0.json", vol))!).levels).toBeTruthy();
    expect(await readPlanText(JOB, "nekorrektna/versiya-2.json", vol)).toBeNull();
    expect(await readPlanText(JOB, null, vol)).toBeNull();
    expect(await readPlanText(JOB, "../secret.json", vol)).toBeNull();
    expect(await readPlanText("../" + JOB, "nekorrektna/versiya-0.json", vol)).toBeNull();
  });
  it("лист — по имени в корне тома, тип по байтам", async () => {
    const f = await readFoto(FOTO, vol);
    expect(f?.type).toBe("image/jpeg");
    expect(f!.bytes.length).toBeGreaterThan(1000);
  });
  it("кривое имя, чужой путь, нет файла, null — null", async () => {
    expect(await readFoto("../secret.json", vol)).toBeNull();
    expect(await readFoto("secret.json", vol)).toBeNull();
    expect(await readFoto("G".repeat(22) + ".jpg", vol)).toBeNull();
    expect(await readFoto(null, vol)).toBeNull();
  });
  it("не картинка под именем .jpg — не отдаём", async () => {
    const name = "H".repeat(22) + ".jpg";
    writeFileSync(path.join(vol, name), "<html>не картинка</html>");
    expect(await readFoto(name, vol)).toBeNull();
  });
});

describe("dorabotkaShow", () => {
  it("рамки из записи; итог и причина из meta без слова «нейросеть»", async () => {
    const d = await dorabotkaShow(JOB, { nomer: 1, oblasti: [{ n: 1, uroven: "L0", oblast_m: { x1: 1, y1: 1, x2: 2, y2: 2 } }], sostoyanie: "sboj", result_version: null, zhurnal_dir: "nekorrektna/dorabotka-1" }, vol);
    expect(d.zhurnalNet).toBe(false);
    expect(d.ramki).toHaveLength(1);
    expect(d.zhurnal).toMatchObject({ itog: "сбой: правка не слита", prichina: "система не ответила", izmeneno: 1 });
  });
  it("в записи рамок нет — берём из 03-ramki.json журнала", async () => {
    const d = await dorabotkaShow(JOB, { nomer: 1, oblasti: [], sostoyanie: "gotovo", result_version: 2, zhurnal_dir: "nekorrektna/dorabotka-1" }, vol);
    expect(d.ramki).toHaveLength(1);
    expect(d.ramki[0]!.uroven).toBe("L0");
  });
  it("журнала нет (zhurnal_dir null или папка пуста) — «нет», не ошибка", async () => {
    const a = await dorabotkaShow(JOB, { nomer: 2, oblasti: [], sostoyanie: "gotovo", result_version: 3, zhurnal_dir: null }, vol);
    expect(a).toMatchObject({ zhurnalNet: true, zhurnal: null, ramki: [] });
    const b = await dorabotkaShow(JOB, { nomer: 2, oblasti: [], sostoyanie: "gotovo", result_version: 3, zhurnal_dir: "nekorrektna/dorabotka-9" }, vol);
    expect(b.zhurnalNet).toBe(true);
  });
  it("zhurnal_dir наружу — «нет»", async () => {
    const d = await dorabotkaShow(JOB, { nomer: 1, oblasti: [], sostoyanie: "gotovo", result_version: 2, zhurnal_dir: ".." }, vol);
    expect(d.zhurnalNet).toBe(true);
  });
});
