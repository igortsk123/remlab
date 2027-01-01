import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

// Z3004 (план Астры, задача 091, О7): ЗАФИКСИРОВАТЬ состав операций партнёрского API и вызовов консоли «Проверка API» как они есть сейчас —
// до всякой переделки (задачи 092–105 меняют консоль и опираются на этот состав). Тест ничего не запускает: читает файлы на диске,
// поэтому не нужны ни база, ни ключи. Меняется операция, ручка консоли или вызов страницы — тест краснеет, и состав правят осознанно, здесь.
// Что это НЕ проверяет: ответы ручек (их держат partner-api-db, lk-api-proverka-db, partner-api-compose) и выключатель (задача 092).

const ROOT = process.cwd();
const read = (p: string): string => readFileSync(path.join(ROOT, p), "utf8");

// Исходник без комментариев (строчных и блочных): строки и шаблоны целы. Адрес или имя вызова «в шапке-комментарии» проверкой не считаются.
function code(src: string): string {
  let out = "";
  let i = 0;
  while (i < src.length) {
    const c = src[i]!;
    const n = src[i + 1];
    if (c === "/" && n === "/") {
      while (i < src.length && src[i] !== "\n") i++;
      continue;
    }
    if (c === "/" && n === "*") {
      const end = src.indexOf("*/", i + 2);
      i = end < 0 ? src.length : end + 2;
      out += " ";
      continue;
    }
    if (c === '"' || c === "'" || c === "`") {
      let j = i + 1;
      while (j < src.length && src[j] !== c) j += src[j] === "\\" ? 2 : 1;
      out += src.slice(i, j + 1);
      i = j + 1;
      continue;
    }
    out += c;
    i++;
  }
  return out;
}
const readCode = (p: string): string => code(read(p));

/** Аргументы первого вызова `name(…)` в коде без комментариев — по запятым верхнего уровня (вне скобок и строк). null — вызова нет. */
function callArgs(src: string, name: string): string[] | null {
  const m = new RegExp(`\\b${name}\\(`).exec(src);
  if (!m) return null;
  const args: string[] = [];
  let cur = "";
  let depth = 0;
  for (let i = m.index + m[0].length; i < src.length; i++) {
    const c = src[i]!;
    if (c === '"' || c === "'" || c === "`") {
      let j = i + 1;
      while (j < src.length && src[j] !== c) j += src[j] === "\\" ? 2 : 1;
      cur += src.slice(i, j + 1);
      i = j;
      continue;
    }
    if ("([{".includes(c)) depth++;
    else if (")]}".includes(c)) {
      if (depth === 0) {
        args.push(cur.trim());
        return args;
      }
      depth--;
    } else if (c === "," && depth === 0) {
      args.push(cur.trim());
      cur = "";
      continue;
    }
    cur += c;
  }
  return null;
}

/** Адрес запроса записан в аргументе целиком: аргумент — ровно строка с этим адресом, без хвоста (`/limits`, `/limit-old`) и без приставки. С `${…}` — только шаблон в обратных кавычках. */
const isAddress = (arg: string | undefined, addr: string): boolean =>
  arg !== undefined && (addr.includes("${") ? [`\`${addr}\``] : [`"${addr}"`, `'${addr}'`, `\`${addr}\``]).includes(arg);

type Route = { op: string; file: string };

/** Все `route.ts` под папкой: «МЕТОД /путь» (папка `[id]` → `{id}`) и файл. Как в `partner-api-doc.test.ts`, но с файлом — он нужен ниже. */
function routes(dir: string, base = ""): Route[] {
  return readdirSync(path.join(ROOT, dir), { withFileTypes: true }).flatMap((e): Route[] => {
    if (e.isDirectory()) return routes(`${dir}/${e.name}`, `${base}/${e.name.replace(/^\[(\w+)\]$/, "{$1}")}`);
    if (e.name !== "route.ts") return [];
    const file = `${dir}/${e.name}`;
    return [...read(file).matchAll(/export async function (GET|POST|PUT|PATCH|DELETE)\b/g)].map((m) => ({ op: `${m[1]} ${base || "/"}`, file }));
  });
}

const V1_DIR = "app/api/partner/v1";
const CONSOLE_DIR = "app/api/lk/api-proverka";

/** Действующие операции партнёрского API v1 (адрес у всех — `/api/partner/v1`). */
const V1_OPS = [
  "GET /limit",
  "GET /plans/{id}",
  "GET /plans/{id}/vector",
  "GET /proba",
  "POST /ping",
  "POST /plans",
  "POST /plans/{id}/extend",
  "POST /proba",
];

/** Что из них тратит планировку из пакета — и какой вызов тратит (по нему видно в исходнике). Остальные — без расхода. */
const SPENDS: Record<string, string> = { "POST /plans": "prinyatZadanie", "POST /plans/{id}/extend": "extendTour" };

/** Ручки консоли: какую операцию API v1 она вызывает «как есть» (null — своя, к API v1 не ходит). */
const CONSOLE_OPS: Record<string, string | null> = {
  "GET /limit": "GET /limit",
  "POST /plans": "POST /plans",
  "GET /status": "GET /plans/{id}",
  "POST /report": null,
};

const v1 = (): Route[] => routes(V1_DIR);
const consoleRoutes = (): Route[] => routes(CONSOLE_DIR);

describe("операции партнёрского API v1 (как есть)", () => {
  it("на диске ровно 8 операций — без лишних и без пропавших", () => {
    expect(v1().map((r) => r.op).sort()).toEqual([...V1_OPS].sort());
  });

  it("каждая ручка читает ключ партнёра: через partnerOf или actorFromApiKey", () => {
    for (const r of v1()) expect(readCode(r.file), r.op).toMatch(/\b(partnerOf|actorFromApiKey)\(/);
  });

  it("тратят планировку только «отправить» и «продлить»; чтение, проба и ping — без расхода", () => {
    for (const r of v1()) {
      const src = readCode(r.file);
      for (const call of new Set(Object.values(SPENDS))) {
        if (SPENDS[r.op] === call) expect(src, `${r.op} должна звать ${call}`).toMatch(new RegExp(`\\b${call}\\(`));
        else expect(src, `${r.op} не должна звать ${call}`).not.toMatch(new RegExp(`\\b${call}\\b`));
      }
    }
    expect(Object.keys(SPENDS).sort()).toEqual(["POST /plans", "POST /plans/{id}/extend"]);
  });

  it("«Все методы» в инструкции партнёра — те же 8 операций (в обе стороны)", () => {
    const doc = read("docs/partner-api-v1/README.md");
    const table = doc.slice(doc.indexOf("## Все методы"), doc.indexOf("## Подключение и ключи"));
    const listed = [...table.matchAll(/`(GET|POST|PUT|PATCH|DELETE) (\/[^`]*)`/g)].map((m) => `${m[1]} ${m[2]}`);
    expect(listed.sort()).toEqual([...V1_OPS].sort());
  });
});

describe("вызовы консоли «Проверка API» (как есть)", () => {
  it("ручек консоли четыре: остаток, загрузка, статус, отчёт", () => {
    expect(consoleRoutes().map((r) => r.op).sort()).toEqual(Object.keys(CONSOLE_OPS).sort());
  });

  it("каждая ручка консоли идёт к ТОЙ операции API v1, что записана выше (импорт обработчика, адрес и обработчик внутри вызова viaPartnerApi)", () => {
    for (const r of consoleRoutes()) {
      const src = readCode(r.file);
      const want = CONSOLE_OPS[r.op];
      const imp = [...src.matchAll(/import \{ (GET|POST) as (\w+) \} from "@\/app\/api\/partner\/v1\/([^"]*)\/route"/g)];
      if (want === null) {
        expect(imp, `${r.op}: к API v1 не ходит`).toHaveLength(0);
        expect(src, r.op).not.toContain("viaPartnerApi");
        continue;
      }
      expect(imp, `${r.op}: один обработчик API v1`).toHaveLength(1);
      const [, method, alias, rel] = imp[0]!;
      expect(`${method} /${rel!.replace(/\[(\w+)\]/g, "{$1}")}`, r.op).toBe(want);
      const addr = `/api/partner/v1/${rel!.replace(/\[(\w+)\]/g, "${$1}")}`;   // plans/[id] → /api/partner/v1/plans/${id}
      expect([...src.matchAll(/\bviaPartnerApi\(/g)], `${r.op}: ровно один вызов viaPartnerApi`).toHaveLength(1);
      const args = callArgs(src, "viaPartnerApi");
      expect(args?.length, `${r.op}: у viaPartnerApi есть адрес и обработчик`).toBeGreaterThanOrEqual(4);
      expect(isAddress(args![2], addr), `${r.op}: адрес запроса в вызове — ровно ${addr}, а не «${args![2]}»`).toBe(true);
      expect(args![3], `${r.op}: вызов идёт в импортированный обработчик ${alias}`).toMatch(new RegExp(`\\b${alias}\\b`));
    }
  });

  it("каждая ручка консоли сперва спрашивает proverkaWho; «write» — только у загрузки", () => {
    for (const r of consoleRoutes()) {
      const src = readCode(r.file);
      expect(src, r.op).toMatch(/await proverkaWho\(req/);
      if (r.op === "POST /plans") expect(src, r.op).toContain("proverkaWho(req, { write: true })");
      else expect(src, r.op).not.toContain("write: true");
    }
  });

  it("консоль зовёт из API v1 только 3 операции; ping, проба, продление и чертёж ей не доступны", () => {
    const reached = Object.values(CONSOLE_OPS).filter((x): x is string => x !== null);
    expect(reached.sort()).toEqual(["GET /limit", "GET /plans/{id}", "POST /plans"]);
    const missing = V1_OPS.filter((o) => !reached.includes(o));
    expect(missing.sort()).toEqual(["GET /plans/{id}/vector", "GET /proba", "POST /ping", "POST /plans/{id}/extend", "POST /proba"].sort());
  });

  it("из консоли расходует только загрузка (POST /plans)", () => {
    const spendingOnConsole = Object.entries(CONSOLE_OPS).filter(([, v1op]) => v1op !== null && v1op in SPENDS).map(([k]) => k);
    expect(spendingOnConsole).toEqual(["POST /plans"]);
  });
});

describe("читалка исходника: комментарии и «почти тот же адрес» не проходят", () => {
  it("code() вырезает комментарии, но не трогает строки", () => {
    const out = code('// /api/partner/v1/limit\nconst a = "/api/x//y"; /* partnerOf( */ f();');
    expect(out).not.toContain("partnerOf");
    expect(out).not.toContain("/api/partner/v1/limit");
    expect(out).toContain('"/api/x//y"');
    expect(out).toContain("f();");
  });
  it("callArgs() делит по запятым верхнего уровня и не видит вызов, оставшийся в комментарии", () => {
    expect(callArgs('via(who, req, "/a/b", (r) => h(r, { p: 1 }), { m: "POST" })', "via")).toEqual(["who", "req", '"/a/b"', "(r) => h(r, { p: 1 })", '{ m: "POST" }']);
    expect(callArgs(code("// via(a)\nx();"), "via")).toBeNull();
  });
  it("isAddress(): нужен весь адрес, с нужными кавычками; хвост и чужой адрес не проходят", () => {
    const a = "/api/partner/v1/limit";
    expect(isAddress(`"${a}"`, a)).toBe(true);
    for (const bad of [`"${a}s"`, `"${a}-old"`, `"${a}/vector"`, `"/ping"`, a]) expect(isAddress(bad, a), bad).toBe(false);
    const b = "/api/partner/v1/plans/${id}";
    expect(isAddress(`\`${b}\``, b)).toBe(true);
    expect(isAddress(`"${b}"`, b)).toBe(false);
    expect(isAddress(`\`${b}/vector\``, b)).toBe(false);
  });
});

describe("страница консоли ↔ ручки (как есть)", () => {
  const view = read("components/lk/ApiProverkaView.tsx");

  it("страница зовёт три ручки (limit, plans, status); «отчёт» есть на сервере, но кнопки на странице нет", () => {
    const called = [...view.matchAll(/\bcall\("(\w+)"/g)].map((m) => m[1]!);
    expect(called.sort()).toEqual(["limit", "plans", "status"]);
    for (const name of called) expect(consoleRoutes().map((r) => r.file), name).toContain(`${CONSOLE_DIR}/${name}/route.ts`);
    expect(view).not.toMatch(/\bcall\("report"/);
    expect(view).not.toContain("api-proverka/report");
  });

  it("метод вызова страницы совпадает с методом ручки: загрузка — POST, остальные — GET", () => {
    expect(view).toMatch(/call\("plans", \{ method: "POST"/);
    expect(view).toMatch(/call\("limit"\)/);
    expect(view).toMatch(/call\("status", undefined,/);
    const methods = Object.fromEntries(consoleRoutes().map((r) => [r.op.split(" ")[1]!.slice(1), r.op.split(" ")[0]!]));
    expect(methods).toEqual({ limit: "GET", plans: "POST", status: "GET", report: "POST" });
  });

  it("карточки страницы: «остаток» и «статус» — без расхода, «отправить» — со списанием, «тур» — без метки", () => {
    const cards = [...view.matchAll(/<ZaprosKarta title=\{tekst\("screen\.card\.(\w+)"[^>]*?\bspisyvaet(?:=\{(true|false)\})?/g)].map((m) => [m[1], m[2] ?? "true"]);
    expect(cards).toEqual([["limit", "false"], ["send", "true"], ["status", "false"]]);
    expect(view).toMatch(/<ZaprosKarta title=\{tekst\("screen\.card\.tour", lang\)\} lang=\{lang\}>/);   // у карточки «тур» метки нет — она ничего не вызывает
  });
});
