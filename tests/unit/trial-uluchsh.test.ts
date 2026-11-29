import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { trialUluchshIn, ULUCHSH_STATES, ULUCHSH_WHY } from "@/contracts/trial-uluchsh";
import { ULUCHSH_SLOW_SEC, bannerText, elapsed, uluchshWords } from "@/lib/trial/uluchsh";
import { ZADANIE_A8, ZADANIE_A8_MD5, zadanieText } from "@/lib/trial/uluchsh-zadanie";
import { ULUCHSH_NAME_RE, uluchshPath } from "@/lib/trial/uluchsh-store";

// /try С3 улучшатель: слова плашки, текст задания A8 (= файл в tools/, md5 67b1d30f), контракт воркера, имя картинки. Без базы.

describe("улучшатель (С3): плашка, задание, контракт", () => {
  it("время «м:сс» и плашка по состоянию; после 2 мин — «дольше обычного»; шага не было — плашки нет", () => {
    expect([elapsed(0), elapsed(40), elapsed(125), elapsed(-3)]).toEqual(["0:00", "0:40", "2:05", "0:00"]);
    expect(bannerText(null, null, 10, "ru")).toBeNull();
    expect(bannerText("wait", null, 40, "ru")).toBe("План помечен как некачественный — улучшаем фото · идёт 0:40 · обычно до минуты");
    expect(bannerText("wait", null, ULUCHSH_SLOW_SEC, "ru")).toContain("дольше обычного");
    expect(bannerText("fail", "chertezh", 0, "ru")).toBe("План помечен как некачественный — улучшить не вышло: схема не прошла проверку чертежа — строим по исходнику");
    expect(bannerText("off", null, 0, "en")).toBe("Plan marked as low quality — improver is off — building from the original");
    expect(bannerText("ok", null, 0, "ru")).toContain("улучшили фото");
  });

  it("причины словами — все 5, RU и EN", () => {
    for (const lang of ["ru", "en"] as const) for (const w of ULUCHSH_WHY) expect(uluchshWords(lang).why[w].length).toBeGreaterThan(5);
  });

  it("задание A8 на странице = файл tools/floorplan/uluchsh/ZADANIE-A8.md побайтно; размер подставляется", () => {
    const file = readFileSync(path.join(process.cwd(), "tools/floorplan/uluchsh/ZADANIE-A8.md"));
    expect(createHash("md5").update(file).digest("hex")).toBe(ZADANIE_A8_MD5);
    expect(createHash("md5").update(ZADANIE_A8, "utf8").digest("hex")).toBe(ZADANIE_A8_MD5);
    expect(zadanieText(432, 540)).toContain('viewBox="0 0 432 540"');
    expect(zadanieText(null, null)).toContain("{W}");
  });

  it("контракт воркера: состояния = CHECK 051; причина только у fail; картинка только у ok/fail", () => {
    const sql = readFileSync(path.join(process.cwd(), "db/init/051-trial-uluchshatel.sql"), "utf8");
    expect(sql).toContain(`in (${ULUCHSH_STATES.map((s) => `'${s}'`).join(", ")})`);
    expect(sql).toContain(`in (${ULUCHSH_WHY.map((s) => `'${s}'`).join(", ")})`);
    const id = "A".repeat(22);
    expect(trialUluchshIn.safeParse({ id, state: "wait" }).success).toBe(true);
    expect(trialUluchshIn.safeParse({ id, state: "fail", why: "limit" }).success).toBe(true);
    expect(trialUluchshIn.safeParse({ id, state: "fail" }).success).toBe(false);
    expect(trialUluchshIn.safeParse({ id, state: "ok", why: "limit" }).success).toBe(false);
    expect(trialUluchshIn.safeParse({ id, state: "off", webp: "QUJDRA".repeat(4) }).success).toBe(false);
    expect(trialUluchshIn.safeParse({ id, state: "ok", webp: "<svg/>" }).success).toBe(false);
  });

  it("имя картинки: только `<id>.uluchsh.webp`, без выхода из папки и без SVG", () => {
    const id = "A".repeat(22);
    expect(ULUCHSH_NAME_RE.test(`${id}.uluchsh.webp`)).toBe(true);
    for (const bad of [`${id}.uluchsh.svg`, `../${id}.uluchsh.webp`, `${id}.src.webp`, "x.uluchsh.webp"]) expect(uluchshPath("/data", bad)).toBeNull();
    expect(uluchshPath("/data", `${id}.uluchsh.webp`)).toBe(`/data/${id}.uluchsh.webp`);
  });
});
