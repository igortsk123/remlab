import { readdirSync, readFileSync, statSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

// Z177 · волна 0, P0 №1: со стенда никаких переходов на прод. Страж: в серверном и страничном коде нет боевых адресов
// (`rem-lab.online`, `remont-lab.online`), кроме перечисленных ниже мест, где это осознанно (имя по умолчанию, текст инструкции).
// Новая ссылка наружу строится через `tourOrigin(req)` / `publicOrigin(req)` из `lib/http/origin.ts`, а не литералом.
const ROOT = process.cwd();
const PROD = /(rem-lab|remont-lab)\.online/;
const DIRS = ["app", "lib", "components", "contracts"];

/** Допущенные файлы: причина в комментарии. Список растёт ТОЛЬКО по слову директора (каждая строка — риск ссылки со стенда на прод). */
const ALLOWED = new Map<string, string>([
  ["lib/http/origin.ts", "основное имя сайта и разбор боевых имён — единственный источник"],
  ["lib/partner-api/doc-files.ts", "текст инструкции партнёру (вставляется генератором из docs/)"],
  ["lib/partner-api/primery-koda-text.ts", "примеры кода партнёру: адрес API по умолчанию (REMONTLAB_API_BASE) — боевой по смыслу, как в инструкции (a1 21:03, n55)"],
  ["lib/partner-api/primery-koda.ts", "вывод стенда в примере: ссылка на тур в виде для партнёра, как в инструкции (a1 21:03, n55)"],
  ["components/partner-docs/ApiDocs.tsx", "текст страницы документации API"],
  ["lib/ratelimit/http.ts", "имя русского входа ruapi.rem-lab.online по умолчанию (RUAPI_HOSTS)"],
  ["lib/metrika.ts", "комментарий: имя сайта счётчика"],
  ["app/viz-actions.ts", "APP_URL ?? боевое — на стенде APP_URL задан"],
  ["lib/partners/demo-data.ts", "APP_URL || боевое — на стенде APP_URL задан"],
  ["lib/subscription/mail.ts", "письмо подписки уходит с прода: адрес сайта по умолчанию боевой, на стенде задаётся PUBLIC_SITE_URL (a3)"],
  ["app/api/leads/tg-client/route.ts", "текст бота заявок (не ссылка со стенда); решение Б/директора, P2"],
]);

function walk(dir: string, out: string[]): void {
  for (const name of readdirSync(dir)) {
    if (name === "node_modules" || name.startsWith(".")) continue;
    const full = path.join(dir, name);
    const st = statSync(full);
    if (st.isDirectory()) walk(full, out);
    else if (/\.(ts|tsx)$/.test(name)) out.push(full);
  }
}

describe("боевые адреса в коде (Z177, ссылки со стенда)", () => {
  const files: string[] = [];
  for (const d of DIRS) walk(path.join(ROOT, d), files);
  const hits = files
    .map((f) => ({ rel: path.relative(ROOT, f).split(path.sep).join("/"), text: readFileSync(f, "utf8") }))
    .filter((x) => PROD.test(x.text))
    .map((x) => x.rel);

  it("нет боевых адресов вне допущенного списка", () => {
    const stray = hits.filter((rel) => !ALLOWED.has(rel));
    expect(stray, `новый боевой адрес в: ${stray.join(", ")} — строить ссылку через tourOrigin/publicOrigin`).toEqual([]);
  });

  it("ссылки на тур строит tourOrigin: mainOrigin снаружи origin.ts не вызывают (он всегда ведёт на боевое имя)", () => {
    const users = files
      .map((f) => ({ rel: path.relative(ROOT, f).split(path.sep).join("/"), text: readFileSync(f, "utf8") }))
      .filter((x) => x.rel !== "lib/http/origin.ts" && /\bmainOrigin\s*\(/.test(x.text))
      .map((x) => x.rel);
    expect(users, `заменить mainOrigin на tourOrigin: ${users.join(", ")}`).toEqual([]);
  });

  it("список допущенных не врёт: каждый файл из него существует и содержит боевой адрес", () => {
    const stale = [...ALLOWED.keys()].filter((rel) => !hits.includes(rel));
    expect(stale, `убрать из списка (адреса там больше нет): ${stale.join(", ")}`).toEqual([]);
  });
});
