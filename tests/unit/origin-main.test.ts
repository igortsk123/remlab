import { afterEach, describe, expect, it } from "vitest";
import { SITE_ORIGIN, mainOrigin, publicOrigin, tourOrigin } from "@/lib/http/origin";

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

  it("tourOrigin: боевой APP_URL (и его отсутствие) — основное имя, как mainOrigin", () => {
    for (const app of [undefined, "https://remont-lab.online", "https://rem-lab.online", "https://www.rem-lab.online/", "https://api.remont-lab.online"]) {
      process.env = { ...ENV, APP_URL: app, TOUR_PUBLIC_BASE_URL: undefined };
      if (app === undefined) delete process.env.APP_URL;
      expect(tourOrigin(req({ "x-forwarded-host": "evil.example" })), String(app)).toBe("https://rem-lab.online");
    }
  });

  it("tourOrigin: на стенде ссылка остаётся на стенде (APP_URL не боевой), в production тоже", () => {
    process.env = { ...ENV, NODE_ENV: "production", APP_URL: "https://192.168.0.44:8443" };
    delete process.env.TOUR_PUBLIC_BASE_URL;
    expect(tourOrigin(req({ "x-forwarded-host": "rem-lab.online" }))).toBe("https://192.168.0.44:8443");
    process.env.APP_URL = "https://stend.example:8443/";
    expect(tourOrigin(req())).toBe("https://stend.example:8443");
  });

  it("tourOrigin: TOUR_PUBLIC_BASE_URL главнее APP_URL; кривое значение — как не задано", () => {
    process.env = { ...ENV, APP_URL: "https://192.168.0.44:8443", TOUR_PUBLIC_BASE_URL: "https://tour.stend.example" };
    expect(tourOrigin(req())).toBe("https://tour.stend.example");
    for (const bad of ["tour.stend.example", "ftp://x.example", "https://x.example/путь", "https://u:p@x.example", "https://x.example/?q=1", ""]) {
      process.env.TOUR_PUBLIC_BASE_URL = bad;
      expect(tourOrigin(req()), bad).toBe("https://192.168.0.44:8443");
    }
  });

  it("вне production на localhost — свой адрес (стенд, тесты); в production — основное имя", () => {
    expect(mainOrigin(req({ host: "localhost:3534" }))).toBe("http://localhost:3534");
    process.env = { ...process.env, NODE_ENV: "production" };
    expect(mainOrigin(req({ host: "localhost:3534" }))).toBe("https://rem-lab.online");
  });
});
