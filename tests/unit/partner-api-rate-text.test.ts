import { readFileSync } from "node:fs";
import path from "node:path";

import { afterAll, beforeAll, describe, expect, it, vi } from "vitest";

import { PARTNER_API_ERRORS } from "@/contracts/partner-api";

// Z177-n41 (находка a6, n39 ❗2): ответ 429 API партнёров — «Слишком много запросов подряд. Подождите немного и попробуйте снова.»
// (`lib/ratelimit/http.ts:limitResponse`), а в списке ошибок `PARTNER_API_ERRORS.rate_limited` стояла другая фраза («…подождите столько
// секунд, сколько в Retry-After…»). Теперь фраза списка = фраза ответа, и строка живёт в одном месте (`lib/ratelimit/text.ts`).
// Ограничитель подменён: «частота превышена» — без Redis и базы; сам ответ собирает настоящая обвязка ручек (`partnerOf`).

vi.mock("@/lib/ratelimit", async (orig) => ({
  ...(await orig<typeof import("@/lib/ratelimit")>()),
  checkLimits: async () => ({ ok: false, reason: "rate", retryAfterSec: 7 }),
}));

const ROOT = process.cwd();
const read = (f: string) => readFileSync(path.join(ROOT, f), "utf8");

beforeAll(() => { vi.stubEnv("PARTNER_API", "1"); });
afterAll(() => { vi.unstubAllEnvs(); });

describe("Z177-n41: 429 API партнёров — код rate_limited и фраза из PARTNER_API_ERRORS", () => {
  it("запрос без ключа сверх частоты: 429, rate_limited, фраза = PARTNER_API_ERRORS.rate_limited, Retry-After из ограничителя", async () => {
    const { partnerOf } = await import("@/lib/partner-api/http");
    const r = await partnerOf(new Request("https://api.example/api/partner/v1/limit"));
    expect("res" in r).toBe(true);
    const res = (r as { res: Response }).res;
    expect(res.status).toBe(429);
    expect(res.headers.get("retry-after")).toBe("7");
    const body = (await res.json()) as { error: string; message: string };
    expect(body.error).toBe("rate_limited");
    expect(body.message).toBe(PARTNER_API_ERRORS.rate_limited);
    expect(body.message).toBe("Слишком много запросов подряд. Подождите немного и попробуйте снова.");
  });

  it("строка — в одном месте: lib/ratelimit/text.ts; ни ответ, ни контракт своей копии не держат", () => {
    const phrase = "Слишком много запросов подряд";
    const files = ["lib/ratelimit/text.ts", "lib/ratelimit/http.ts", "lib/ratelimit/index.ts", "contracts/partner-api.ts", "lib/partner-api/http.ts"];
    const where = files.filter((f) => read(f).includes(phrase));
    expect(where).toEqual(["lib/ratelimit/text.ts"]);
    expect(read("contracts/partner-api.ts")).not.toMatch(/сколько в Retry-After/);
  });

  it("про Retry-After по-прежнему говорит документ партнёра (таблица «Ошибки»)", () => {
    expect(read("docs/partner-api-v1/README.md")).toMatch(/\| 429 \| `rate_limited` \|[^\n]*Retry-After/);
  });
});
