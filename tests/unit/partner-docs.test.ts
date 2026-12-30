import { execFileSync } from "node:child_process";
import { createHmac, timingSafeEqual } from "node:crypto";
import { existsSync, readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { hrefOf, LK_DOCS_HREF, PRIMER_HREF, PUBLIC_DOCS_HREF, sections, tocLabel } from "@/components/partner-docs/ApiDocs";
import { hasOwnHeader } from "@/components/SiteHeader";
import { SITE_HOST } from "@/lib/partner-api/adres";
import { LK_ITEMS } from "@/components/lk/menu";
import { PARTNER_API_ERRORS } from "@/contracts/partner-api";
import { newWebhookSecret, signatureHeader } from "@/lib/partner-api/webhook";
import { inline, parse, slug, toc } from "@/lib/partner-api/doc-md";
import { PARTNER_API_DOC_MD, PARTNER_API_PRIMER } from "@/lib/partner-api/doc-files";

// «Инструкция для программиста» (Z119, владелец TG 5188): страница показывает ту же инструкцию, что проверяет тест `partner-api-doc`, — ничего не теряет и не дописывает.

const ROOT = process.cwd();
const DIR = path.join(ROOT, "docs/partner-api-v1");
const read = (f: string) => readFileSync(path.join(ROOT, f), "utf8");

describe("тексты страницы = docs/partner-api-v1", () => {
  it("doc-files.ts собран из README.md и primer.mjs без отставания", () => {
    expect(PARTNER_API_DOC_MD).toBe(readFileSync(path.join(DIR, "README.md"), "utf8"));
    expect(PARTNER_API_PRIMER).toBe(readFileSync(path.join(DIR, "primer.mjs"), "utf8"));
    expect(execFileSync("node", ["tools/ops/partner_api_doc_files.mjs", "--check"], { cwd: ROOT, encoding: "utf8" })).toContain("совпадает");
  });

  it("разбор не теряет текст: каждая непустая строка инструкции попала в блоки (без разметки)", () => {
    const blocks = parse(PARTNER_API_DOC_MD);
    const flat = (inl: ReturnType<typeof inline>) => inl.map((x) => x.v).join("");
    const shown = blocks
      .flatMap((b) =>
        b.t === "h" ? [b.text] : b.t === "p" ? [flat(b.inl)] : b.t === "code" ? [b.text] : b.t === "table" ? [...b.head, ...b.rows.flat()].map(flat) : b.items.map(flat),
      )
      .join("\n");
    const norm = (s: string) => s.replace(/\*\*|`/g, "").replace(/\[([^\]]+)\]\([^)]+\)/g, "$1").replace(/\s+/g, " ");
    const words = (s: string) => norm(s).split(" ").filter((w) => w && !/^(#{1,3}|-|\d+\.|\||[|:\- ]+)$/.test(w) && !/^```/.test(w));
    const missing = words(PARTNER_API_DOC_MD).filter((w) => !norm(shown).includes(w.replace(/\|/g, "")));
    expect(missing).toEqual([]);
  });

  it("каждый блок кода инструкции — на странице целиком (curl, ответы)", () => {
    const fences = [...PARTNER_API_DOC_MD.matchAll(/^```\S*\n([\s\S]*?)\n```$/gm)].map((m) => m[1]!);
    const codes = parse(PARTNER_API_DOC_MD).flatMap((b) => (b.t === "code" ? [b.text] : []));
    expect(fences.length).toBeGreaterThanOrEqual(10);
    expect(codes).toEqual(fences);
    expect(codes.filter((c) => c.includes("curl")).length).toBeGreaterThanOrEqual(5);
  });

  it("разделы, о которых просил владелец: ключ, отправка, статус, сообщения и подпись, смена секрета, лимит, ошибки", () => {
    const t = toc(parse(PARTNER_API_DOC_MD)).map((x) => x.text);
    for (const s of ["Подключение", "Отправить планировку", "Статус", "Чертёж", "Лимит", "Сообщения", "Ошибки"]) expect(t.some((x) => x.includes(s)), s).toBe(true);
    expect(PARTNER_API_DOC_MD).toContain("**Смена секрета.**");
    expect(PARTNER_API_DOC_MD).toMatch(/старый действует ещё 24 часа/);
    expect(read("lib/partner-api/webhook.ts")).toContain("interval '24 hours'");   // срок перехода в тексте = в коде
    const ids = sections(parse(PARTNER_API_DOC_MD)).map((s) => s.id);
    expect(new Set(ids).size).toBe(ids.length);                                       // якоря не повторяются
  });

  it("настоящий адрес API (тот, где Caddy пропускает /api/partner/v1), без заглушек", () => {
    const caddy = read("caddy/Caddyfile");
    // имя сайта в инструкции — основное имя `rem-lab.online` (ADR-0571) из общей константы; оно в списке имён первого блока Caddyfile
    // («remont-lab.online, rem-lab.online {»), а блок @partnerapi — внутри него, а не у другого имени
    const sites = [...caddy.matchAll(/^([a-z0-9.-]+\.[a-z]+(?:, [a-z0-9.-]+\.[a-z]+)*) \{$/gm)].map((m) => ({ hosts: m[1]!.split(", "), at: m.index! }));
    const host = SITE_HOST;
    expect(host).toBe("rem-lab.online");
    expect(sites[0]?.hosts).toContain(host);
    const api = caddy.indexOf("path /api/partner/v1/*");
    expect(api).toBeGreaterThan(0);
    expect(sites.filter((s) => s.at < api).at(-1)?.hosts).toContain(host);
    for (const src of [PARTNER_API_DOC_MD, PARTNER_API_PRIMER]) {
      expect(src).toContain(`https://${host}/api/partner/v1`);
      expect(src).not.toContain("<адрес API>");
    }
  });

  it("как получить ключ — правда о сегодняшнем дне: пока в кабинете нет страницы «Ключи API», ключ выдаёт менеджер; появилась — текст заменить", () => {
    // директор 24.12 (k6-❓7): до страницы /lk/klyuchi (план Z120, шаг «Ключи») — «Ключ выдаёт менеджер RemLab в админке, напишите нам».
    // Тест сам переключится: когда страница ключей появится в кабинете, он потребует текст «создаёте сами» и упадёт на старом.
    const estStranica = ["app/lk/(kabinet)/klyuchi/page.tsx", "app/lk/klyuchi/page.tsx"].some((f) => existsSync(path.join(ROOT, f)));
    if (estStranica) {
      // путь в тексте — настоящие надписи кабинета: пункт меню страницы ключей и кнопки на ней (r7, 25.12: на main пункт — «Подключение сайта»)
      const punkt = LK_ITEMS.find((i) => i.href === "/lk/klyuchi")?.label;
      expect(punkt).toBeTruthy();
      expect(PARTNER_API_DOC_MD).toContain(`кабинет партнёра → «${punkt}» → «Создать ключ»`);
      expect(PARTNER_API_DOC_MD).toContain("(«Отозвать»)");
      const ekran = read("components/lk/KeysView.tsx");
      expect(ekran).toContain(">Создать ключ<");
      expect(ekran).toContain(">Отозвать<");
      expect(PARTNER_API_DOC_MD).not.toContain("выдаёт менеджер RemLab");
      expect(PARTNER_API_DOC_MD).not.toContain("напишите нам: отзовём");
    } else {
      expect(PARTNER_API_DOC_MD).toContain("выдаёт менеджер RemLab в админке");
      expect(PARTNER_API_DOC_MD).toContain("напишите нам: отзовём старый и выдадим новый");
      expect(PARTNER_API_DOC_MD).not.toMatch(/«Ключи API» → «(Создать ключ|Отозвать)»/);
    }
  });

  it("адрес для сообщений и секрет подписи — сам партнёр в кабинете: путь и кнопки — настоящие надписи экрана (директор 25.12, Z119)", () => {
    expect(existsSync(path.join(ROOT, "app/lk/(kabinet)/klyuchi/page.tsx"))).toBe(true);
    const punkt = LK_ITEMS.find((i) => i.href === "/lk/klyuchi")?.label;
    const ekran = read("components/lk/KeysView.tsx");
    expect(ekran).toContain('label="Адрес для сообщений"');
    expect(ekran).toContain('"Сохранить и выдать пароль"');
    expect(ekran).toContain(">Сменить пароль сообщений<");
    expect(PARTNER_API_DOC_MD).toContain(`кабинет партнёра → «${punkt}» → «Адрес для сообщений»`);
    expect(PARTNER_API_DOC_MD).toContain("«Сохранить и выдать пароль»");
    expect(PARTNER_API_DOC_MD).toContain("«Сменить пароль сообщений»");
    // смена адреса секрет не меняет — так делает кабинет (lib/lk/keys.ts saveWebhookUrl)
    expect(read("lib/lk/keys.ts")).toContain("смена адреса секрет не трогает");
    expect(PARTNER_API_DOC_MD).toContain("смена адреса секрет не меняет");
    for (const staroe of ["вы сообщаете нам", "выдаём, когда задаём адрес", "мы задаём новый адрес", "вы просите новый секрет"]) {
      expect(PARTNER_API_DOC_MD).not.toContain(staroe);
    }
  });
});

describe("коды ошибок инструкции = коды API (r6, Z119)", () => {
  // таблица «Ошибки»: | 400 | `bad_ref` | … — и упоминания в тексте вида `401 unauthorized`
  const table = [...PARTNER_API_DOC_MD.matchAll(/^\| (\d{3}) \| ([^|]+) \|/gm)].flatMap((m) =>
    [...m[2]!.matchAll(/`([a-z_]+)`/g)].map((c) => ({ status: Number(m[1]), code: c[1]! })),
  );
  const inText = [...PARTNER_API_DOC_MD.matchAll(/`(\d{3}) ([a-z_]+)`/g)].map((m) => ({ status: Number(m[1]), code: m[2]! }));
  // rate_limited отвечает общий ограничитель частоты (`lib/ratelimit/http.ts`), им пользуются ручки партнёров (`lib/partner-api/http.ts`)
  const RATE_LIMITED = read("lib/partner-api/http.ts").includes('from "@/lib/ratelimit/http"') && read("lib/ratelimit/http.ts").includes('error: "rate_limited"');
  const known = (code: string) => code in PARTNER_API_ERRORS || (code === "rate_limited" && RATE_LIMITED);

  it("каждый код из документа есть в PARTNER_API_ERRORS (или это rate_limited ограничителя частоты)", () => {
    expect(table.length).toBeGreaterThanOrEqual(20);
    expect(inText.length).toBeGreaterThanOrEqual(5);
    expect([...table, ...inText].filter((x) => !known(x.code)).map((x) => `${x.status} ${x.code}`)).toEqual([]);
  });

  it("у кода в тексте тот же ответ, что в таблице «Ошибки»", () => {
    const byCode = new Map<string, number[]>();
    for (const x of table) byCode.set(x.code, [...(byCode.get(x.code) ?? []), x.status]);
    expect(inText.filter((x) => !(byCode.get(x.code) ?? []).includes(x.status)).map((x) => `${x.status} ${x.code}`)).toEqual([]);
  });

  it("каждый ответ кода papiFail(<ответ>, \"<код>\") — в таблице с тем же числом", () => {
    const files = ["app/api/partner/v1", "lib/partner-api"].flatMap((d) =>
      (readdirSync(path.join(ROOT, d), { recursive: true }) as string[]).filter((f) => /\.tsx?$/.test(f)).map((f) => read(path.join(d, f))),
    );
    const calls = files.flatMap((src) => [...src.matchAll(/papiFail\((\d{3}), "([a-z_]+)"/g)].map((m) => ({ status: Number(m[1]), code: m[2]! })));
    expect(calls.length).toBeGreaterThanOrEqual(10);
    expect(calls.filter((c) => !table.some((t) => t.status === c.status && t.code === c.code)).map((c) => `${c.status} ${c.code}`)).toEqual([]);
  });
});

describe("разбор markdown", () => {
  it("строка: код, жирный, ссылка; внутри кода звёздочки не трогаем", () => {
    expect(inline("а `x**y` **б** [в](https://e.x) г")).toEqual([
      { t: "text", v: "а " },
      { t: "code", v: "x**y" },
      { t: "text", v: " " },
      { t: "b", v: "б" },
      { t: "text", v: " " },
      { t: "a", v: "в", href: "https://e.x" },
      { t: "text", v: " г" },
    ]);
  });
  it("таблица, список с продолжением, код, якорь по-русски", () => {
    const b = parse("## 1. Отправить — `POST /plans`\n\n| A | B |\n|---|---|\n| `x` | y |\n\n- раз\n  два\n- три\n\n```json\n{ }\n```\n");
    expect(b[0]).toMatchObject({ t: "h", level: 2, id: "1-отправить-post-plans" });
    expect(b[1]).toMatchObject({ t: "table", rows: [[[{ t: "code", v: "x" }], [{ t: "text", v: "y" }]]] });
    expect(b[2]).toEqual({ t: "ul", items: [[{ t: "text", v: "раз два" }], [{ t: "text", v: "три" }]] });
    expect(b[3]).toEqual({ t: "code", lang: "json", text: "{ }" });
    expect(slug("Ошибки")).toBe("ошибки");
  });
});

describe("короткая проверка подписи из инструкции (```js) — работает как наша подпись", () => {
  it("наша подпись — да (и при смене секрета — каждым из двух); чужой секрет, правка тела, старое время — нет", () => {
    const js = parse(PARTNER_API_DOC_MD).flatMap((b) => (b.t === "code" && b.lang === "js" ? [b.text] : []));
    expect(js).toHaveLength(1);
    const body = js[0]!.replace(/^import .*$/m, "");
    const verify = new Function("createHmac", "timingSafeEqual", `${body}\nreturn verify;`)(createHmac, timingSafeEqual) as (s: string, h: Record<string, string>, b: string) => boolean;
    const [oldS, newS, other] = [newWebhookSecret(), newWebhookSecret(), newWebhookSecret()];
    const ts = Math.floor(Date.now() / 1000);
    const b = JSON.stringify({ type: "plan.ready", data: { planId: "x" } });
    const h = { "webhook-id": "msg_1", "webhook-timestamp": String(ts), "webhook-signature": signatureHeader([newS, oldS], "msg_1", ts, b) };
    expect(verify(newS, h, b)).toBe(true);
    expect(verify(oldS, h, b)).toBe(true);
    expect(verify(other, h, b)).toBe(false);
    expect(verify(newS, h, b.replace("x", "y"))).toBe(false);
    expect(verify(newS, { ...h, "webhook-timestamp": String(ts - 301) }, b)).toBe(false);
  });
});

describe("страница и новый прод", () => {
  it("кабинет: пункт «Инструкция для программиста» ведёт на /lk/dokumentaciya; не вошёл — на открытую страницу; в кабинете — ссылка без входа (share)", () => {
    expect(LK_ITEMS.find((i) => i.label === "Инструкция для программиста")?.href).toBe(LK_DOCS_HREF);
    expect(LK_DOCS_HREF).toBe("/lk/dokumentaciya");
    const lk = read("app/lk/dokumentaciya/page.tsx");
    expect(lk).toContain("redirect(PUBLIC_DOCS_HREF)");
    expect(lk).toContain("<ApiDocs share ");   // Z177-n55: рядом — что знаем про ключи партнёра (primery)
  });
  it("открытая — /partner/api без входа и без базы (force-static), своя шапка вместо шапки сайта, без ссылок в несуществующий кабинет", () => {
    expect(PUBLIC_DOCS_HREF).toBe("/partner/api");
    const pub = read("app/partner/api/page.tsx");
    expect(pub).not.toMatch(/partnerSession|requirePartner|cookies\(/);
    expect(pub).toContain('dynamic = "force-static"');
    expect(hasOwnHeader(PUBLIC_DOCS_HREF)).toBe(true);
    expect(hasOwnHeader("/partner/report")).toBe(false);
    expect(hasOwnHeader("/")).toBe(false);
    for (const m of pub.matchAll(/href="(\/[^"]*)"/g)) {
      const p = m[1]!.replace(/^\//, "");
      expect(existsSync(path.join(ROOT, "app", p, "page.tsx")) || existsSync(path.join(ROOT, "app", p, "route.ts")), m[1]).toBe(true);
    }
  });
  it("Caddyfile.rem-lab пропускает страницу и пример (только GET/HEAD) там же, где API; таблица прода это проверяет", () => {
    const cf = read("caddy/Caddyfile.rem-lab");
    const block = cf.slice(cf.indexOf("(site_partner_api) {"), cf.indexOf("\n}\n", cf.indexOf("(site_partner_api) {")));
    expect(block).toMatch(/@partnerdocs \{\s*method GET HEAD\s*path (\S+) (\S+)\s*\}/);
    const [, a, b] = block.match(/@partnerdocs \{\s*method GET HEAD\s*path (\S+) (\S+)\s*\}/)!;
    expect([a, b]).toEqual([PUBLIC_DOCS_HREF, PRIMER_HREF]);
    expect(block).toContain("handle @partnerdocs");
    expect(block).toContain("path /api/partner/v1/*");
    const rows = (JSON.parse(read("caddy/rem-lab-matrix.json")) as { cases: { host: string; method: string; path: string; x: string }[] }).cases;
    const x = (host: string, method: string, p: string) => rows.find((r) => r.host === host && r.method === method && r.path === p)?.x;
    for (const host of ["site", "mirror"]) {
      for (const p of [PUBLIC_DOCS_HREF, PRIMER_HREF]) for (const m of ["GET", "HEAD"]) expect(x(host, m, p), `${host} ${m} ${p}`).toBe("app");
      expect(x(host, "POST", PUBLIC_DOCS_HREF)).toBe("404");
    }
    for (const host of ["api", "ru"]) expect(x(host, "GET", PUBLIC_DOCS_HREF)).toBe("404");
  });
  it("пример программы — скачиванием по адресу, который пропускает новый прод; ссылки инструкции", () => {
    expect(PRIMER_HREF).toBe(`${PUBLIC_DOCS_HREF}/primer.mjs`);
    expect(read("app/partner/api/primer.mjs/route.ts")).toContain("attachment");
    expect(hrefOf("primer.mjs")).toBe(PRIMER_HREF);
    expect(hrefOf("https://www.standardwebhooks.com/")).toBe("https://www.standardwebhooks.com/");
    expect(tocLabel("Статус планировки (`GET /plans/{id}`)")).toBe("Статус планировки");
    expect(tocLabel("Проверка связи (`GET /proba`, `POST /proba`, `POST /ping`)")).toBe("Проверка связи");
    expect(tocLabel("Ошибки")).toBe("Ошибки");
  });
});
