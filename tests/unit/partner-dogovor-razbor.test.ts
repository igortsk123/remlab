import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { MODEL_RAZBORA, PROMPT_RAZBORA, RazborError, razborCherezShlyuz, razbornikPoUmolchaniyu, razbornikZaglushka, type Fajl } from "@/lib/partner/dogovor-razbor";
import { razobrat } from "@/lib/partner/dogovor-polya";

// Разбор договора моделью (Z179): без одобренного промпта боевой вызов выключен; запрос к шлюзу — нужного вида; ключ и текст ответа в ошибки не попадают.

const PDF: Fajl = { name: "d.pdf", mime: "application/pdf", body: Buffer.from("%PDF-1.4 тест") };
const PNG: Fajl = { name: "d.png", mime: "image/png", body: Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 1, 2, 3]) };
const KEY = "ключ-шлюза-секрет-123";
const saved = { ...process.env };
beforeEach(() => { process.env.VERCEL_AI_GATEWAY_KEY = KEY; delete process.env.REMLAB_FAKE_AI; });
afterEach(() => { process.env = { ...saved }; });

type Sent = { url: string; init: RequestInit };
const fakeFetch = (reply: { status?: number; json?: unknown; text?: string }, sent: Sent[] = []): typeof fetch =>
  (async (url: string, init: RequestInit) => {
    sent.push({ url, init });
    return { ok: (reply.status ?? 200) < 400, status: reply.status ?? 200, json: async () => reply.json ?? JSON.parse(reply.text ?? "{}") } as Response;
  }) as unknown as typeof fetch;
const ok = (content: string, usage: Record<string, unknown> = { prompt_tokens: 1809, completion_tokens: 139, cost: 0.00029555 }) => ({ json: { choices: [{ message: { content } }], usage, model: "openai/gpt-6-luna" } });

describe("боевой разбор выключен, пока владелец не одобрил текст", () => {
  it("PROMPT_RAZBORA пока null; без промпта — razbor_off и запрос НЕ уходит", async () => {
    expect(PROMPT_RAZBORA).toBeNull();
    const sent: Sent[] = [];
    await expect(razborCherezShlyuz(PDF, null, fakeFetch(ok("{}"), sent))).rejects.toMatchObject({ kod: "razbor_off" });
    expect(sent).toHaveLength(0);
    await expect(razbornikPoUmolchaniyu()(PDF)).rejects.toMatchObject({ kod: "razbor_off" });
  });
  it("REMLAB_FAKE_AI=1 — заглушка, наружу ничего не идёт", async () => {
    process.env.REMLAB_FAKE_AI = "1";
    const o = await razbornikPoUmolchaniyu()({ ...PDF, name: "obrazec.pdf" });
    expect(o.model).toBe("zaglushka");
    expect(razobrat(o.raw, "2026-12-28").polya.inn.problema).toBeNull();
  });
});

describe("razborCherezShlyuz (с подставным fetch и подставным текстом, не промптом владельца)", () => {
  it("PDF уходит файлом (часть file), картинка — image_url; модель Luna; JSON-ответ; без ключа в теле", async () => {
    const sent: Sent[] = [];
    await razborCherezShlyuz(PDF, "ТЕСТОВЫЙ ТЕКСТ", fakeFetch(ok('{"a":1}'), sent));
    await razborCherezShlyuz(PNG, "ТЕСТОВЫЙ ТЕКСТ", fakeFetch(ok('{"a":1}'), sent));
    const [pdf, png] = sent.map((s) => JSON.parse(String(s.init.body)) as { model: string; response_format: unknown; max_tokens: number; messages: { content: Record<string, unknown>[] }[] });
    expect(sent[0]!.url).toBe("https://ai-gateway.vercel.sh/v1/chat/completions");
    expect(pdf!.model).toBe(MODEL_RAZBORA);
    expect(pdf!.response_format).toEqual({ type: "json_object" });
    expect(pdf!.max_tokens).toBeLessThanOrEqual(2000);
    expect(pdf!.messages[0]!.content[1]).toMatchObject({ type: "file", file: { filename: "dogovor.pdf" } });
    expect(String((pdf!.messages[0]!.content[1] as { file: { file_data: string } }).file.file_data)).toMatch(/^data:application\/pdf;base64,/);
    expect(png!.messages[0]!.content[1]).toMatchObject({ type: "image_url" });
    expect(JSON.stringify([pdf, png])).not.toContain(KEY);
    expect((sent[0]!.init.headers as Record<string, string>).Authorization).toBe(`Bearer ${KEY}`);
  });
  it("токены и цена — из usage шлюза; нет cost — считаем по цене модели", async () => {
    const a = await razborCherezShlyuz(PDF, "т", fakeFetch(ok("{}")));
    expect(a).toMatchObject({ tokensIn: 1809, tokensOut: 139, costUsd: 0.00029555, model: "openai/gpt-6-luna" });
    const b = await razborCherezShlyuz(PDF, "т", fakeFetch(ok("{}", { prompt_tokens: 10000, completion_tokens: 1000 })));
    expect(b.costUsd).toBeCloseTo(10000 * 0.1e-6 + 1000 * 0.5e-6, 9);
  });
  it("нет ключа / шлюз отказал / ответ не JSON — понятные отказы без ключа и без текста ответа", async () => {
    delete process.env.VERCEL_AI_GATEWAY_KEY;
    await expect(razborCherezShlyuz(PDF, "т", fakeFetch(ok("{}")))).rejects.toMatchObject({ kod: "net_klyucha" });
    process.env.VERCEL_AI_GATEWAY_KEY = KEY;
    const e1 = await razborCherezShlyuz(PDF, "т", fakeFetch({ status: 500, json: { error: "ПАСПОРТ 1234 567890" } })).catch((e: RazborError) => e);
    expect(e1).toMatchObject({ kod: "shlyuz" });
    expect(String((e1 as Error).message)).not.toMatch(/ПАСПОРТ|ключ/);
    const e2 = await razborCherezShlyuz(PDF, "т", fakeFetch(ok("это не json ИНН 7812345675"))).catch((e: RazborError) => e);
    expect(e2).toMatchObject({ kod: "ne_json" });
    expect(String((e2 as Error).message)).not.toContain("7812345675");
    const boom = (async () => { throw new Error(`сеть ${KEY}`); }) as unknown as typeof fetch;
    const e3 = await razborCherezShlyuz(PDF, "т", boom).catch((e: RazborError) => e);
    expect(e3).toMatchObject({ kod: "shlyuz" });
    expect(String((e3 as Error).message)).not.toContain(KEY);
  });
});

describe("заглушка", () => {
  it("по имени файла: bad — неверный ИНН, unsigned — без подписи, empty — пусто, boom — сбой", async () => {
    const run = (name: string) => razbornikZaglushka({ ...PDF, name });
    expect(razobrat((await run("bad.pdf")).raw, "2026-12-28").polya.inn.problema).toMatch(/ИНН/);
    expect(razobrat((await run("unsigned.pdf")).raw, "2026-12-28").podpisan).toBe("net");
    expect(razobrat((await run("empty.pdf")).raw, "2026-12-28").polya.inn.value).toBeNull();
    await expect(run("boom.pdf")).rejects.toBeInstanceOf(RazborError);
  });
});
