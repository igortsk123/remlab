// Обход Админа d1 (d1-admin-1, карточка партнёра → «Обзор»): предел одновременных загрузок — словами, а не «загрузок сразу N».
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";

const src = readFileSync("components/lk/PartnerPage.tsx", "utf8");

describe("Обход Админа: Обзор партнёра, «Подключение сайта»", () => {
  it("предел api_concurrent показан как «одновременно до N загрузок»", () => {
    expect(src).toContain("`${keysLine(predely.activeKeys)} · одновременно до ${num(predely.now.concurrent)} загрузок`");
    expect(src).not.toContain("загрузок сразу");
  });
});
