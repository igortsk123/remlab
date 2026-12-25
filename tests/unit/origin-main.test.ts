import { afterEach, describe, expect, it } from "vitest";
import { SITE_ORIGIN, mainOrigin, publicOrigin } from "@/lib/http/origin";

// Адрес ссылки на тур в API (`tourUrl`, Z134): основное имя сайта `rem-lab.online`, а не зеркало `remont-lab.online` (301) и не `api.` (страниц не отдаёт).
const req = (h: Record<string, string> = {}) => new Request("http://0.0.0.0:3000/x", { headers: h });
const ENV = { ...process.env };
afterEach(() => {
  process.env = { ...ENV };
});

describe("основной адрес сайта для ссылок наружу", () => {
  it("по умолчанию — rem-lab.online (не зеркало)", () => {
    expect(SITE_ORIGIN).toBe("https://rem-lab.online");
    expect(publicOrigin(req({ "x-forwarded-host": "evil.example" }))).toBe("https://rem-lab.online");   // чужое имя — основное
  });

  it("mainOrigin: не зависит от имени, через которое пришёл запрос, и от APP_URL", () => {
    process.env.APP_URL = "https://remont-lab.online";
    for (const host of ["remont-lab.online", "rem-lab.online", "api.rem-lab.online", "ruapi.rem-lab.online", "evil.example", "0.0.0.0:3000"]) {
      expect(mainOrigin(req({ "x-forwarded-host": host })), host).toBe("https://rem-lab.online");
    }
    expect(mainOrigin(req())).toBe("https://rem-lab.online");
  });

  it("вне production на localhost — свой адрес (стенд, тесты); в production — основное имя", () => {
    expect(mainOrigin(req({ host: "localhost:3534" }))).toBe("http://localhost:3534");
    process.env = { ...process.env, NODE_ENV: "production" };
    expect(mainOrigin(req({ host: "localhost:3534" }))).toBe("https://rem-lab.online");
  });
});
