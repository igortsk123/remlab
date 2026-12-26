import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { mkdtempSync, readFileSync, existsSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { lkTgLink, lkTgSender } from "@/lib/lk/tg-bot";

// Закрытый стенд (Z148): у контейнера нет выхода наружу, поэтому сообщения боту падают в файл `LK_TG_OUTBOX`, а отправляет их мост на машине.
// Токена бота в контейнере нет. На проде переменной нет — прежняя отправка по токену.

const KEYS = ["LK_TG_TOKEN", "LK_TG_OUTBOX", "LK_TG_BOT"] as const;
const saved: Record<string, string | undefined> = {};
let dir = "";

beforeEach(() => {
  for (const k of KEYS) {
    saved[k] = process.env[k];
    delete process.env[k];
  }
  dir = mkdtempSync(join(tmpdir(), "lk-outbox-"));
});
afterEach(() => {
  for (const k of KEYS) {
    if (saved[k] === undefined) delete process.env[k];
    else process.env[k] = saved[k];
  }
  rmSync(dir, { recursive: true, force: true });
});

describe("бот кабинета: ящик исходящих для стенда без выхода наружу", () => {
  it("ни токена, ни ящика — бота нет (как раньше)", () => {
    expect(lkTgSender()).toBeNull();
    expect(lkTgLink()).toBeNull();
  });

  it("с ящиком бот есть: ссылка на бота показывается, токена не нужно", () => {
    process.env.LK_TG_OUTBOX = join(dir, "out.jsonl");
    expect(lkTgSender()).not.toBeNull();
    expect(lkTgLink()).toBe("https://t.me/Remlabenter_bot?start=lk");
    process.env.LK_TG_BOT = "@Moj_test_bot";
    expect(lkTgLink()).toBe("https://t.me/Moj_test_bot?start=lk");
  });

  it("сообщение ложится строкой JSON; клавиатура — вместе; каждое — новой строкой, папку создаёт", async () => {
    const f = join(dir, "sub", "out.jsonl");
    process.env.LK_TG_OUTBOX = f;
    const send = lkTgSender()!;
    expect(await send(42, "Код: 123456")).toBe(true);
    expect(await send(42, "Поделитесь", { remove_keyboard: true })).toBe(true);
    const lines = readFileSync(f, "utf8").trimEnd().split("\n").map((l) => JSON.parse(l));
    expect(lines).toEqual([
      { chat_id: 42, text: "Код: 123456" },
      { chat_id: 42, text: "Поделитесь", reply_markup: { remove_keyboard: true } },
    ]);
  });

  it("ящик главнее токена: наружу из контейнера не ходим, токен в ящик не попадает", async () => {
    const f = join(dir, "out.jsonl");
    process.env.LK_TG_OUTBOX = f;
    process.env.LK_TG_TOKEN = "123:секрет-в-тесте";
    expect(await lkTgSender()!(7, "привет")).toBe(true);
    expect(readFileSync(f, "utf8")).not.toContain("секрет-в-тесте");
  });

  it("ящик не пишется (путь — файл вместо папки) → false, не исключение", async () => {
    const f = join(dir, "файл");
    process.env.LK_TG_OUTBOX = join(f, "out.jsonl");
    expect(await lkTgSender()!(1, "x")).toBe(true);
    expect(existsSync(join(f, "out.jsonl"))).toBe(true);
    // второй раз: «папка» f — теперь настоящая папка, а мы просим писать в сам файл-как-папку
    process.env.LK_TG_OUTBOX = join(f, "out.jsonl", "ещё", "out.jsonl");
    expect(await lkTgSender()!(1, "x")).toBe(false);
  });
});
