#!/usr/bin/env node
// Пример программы для API планировок remont-lab v1 (инструкция в README.md рядом). Node.js 18+, без пакетов.
//
//   export REMONTLAB_API_BASE=https://remont-lab.online/api/partner/v1
//   export REMONTLAB_API_KEY=rl_test_…
//   node primer.mjs send plan.pdf flat-1024 ["текст объявления"]   : отправить, ответ: номер планировки
//   node primer.mjs wait <id>                                       : ждать готовности (опрос раз в 30 с)
//   node primer.mjs status <id>                                     : статус
//   node primer.mjs vector <id> [json|svg] [файл]                   : чертёж (в файл или на экран)
//   node primer.mjs limit                                           : остаток планировок в лимите
//   REMONTLAB_WEBHOOK_SECRET=whsec_… node primer.mjs webhooks 8080  : принимать сообщения (за вашим https-прокси)
//   node primer.mjs proba [кругов] [минут]                         : проба связи: 1 и 15 МБ туда и обратно (сутки: proba 144 10)
//   node primer.mjs ping                                            : попросить пробное сообщение на ваш адрес
//
// Функции можно взять в свою программу: client(), verifyWebhook(), webhookServer().

import { createHash, createHmac, randomBytes, timingSafeEqual } from "node:crypto";
import { readFile, writeFile } from "node:fs/promises";
import { createServer } from "node:http";
import { basename } from "node:path";
import { pathToFileURL } from "node:url";

/** Ошибка API: `status` это код ответа, `code` это поле `error`, `retryAfterSec` берётся из `Retry-After`. */
export class ApiError extends Error {
  constructor(status, code, message, retryAfterSec = null) {
    super(`${status} ${code}: ${message}`);
    this.status = status;
    this.code = code;
    this.retryAfterSec = retryAfterSec;
  }
}

const pause = (ms) => new Promise((ok) => setTimeout(ok, ms));
const FINAL = new Set(["ready", "failed", "expired"]);
const MB = 1024 * 1024;

/**
 * Клиент API. `base` это адрес API, `key` это ключ; `fetch` и `sleep` можно подменить (тесты).
 * `429`/`503` повторяет сам (до 3 раз, ждёт `Retry-After`, не больше 5 мин).
 */
export function client({ base = process.env.REMONTLAB_API_BASE, key = process.env.REMONTLAB_API_KEY, fetch: doFetch = globalThis.fetch, sleep = pause } = {}) {
  if (!base || !key) throw new Error("нужны REMONTLAB_API_BASE и REMONTLAB_API_KEY");
  const root = base.replace(/\/+$/, "");

  async function call(path, init = {}, retry = true) {
    for (let attempt = 1; ; attempt++) {
      const res = await doFetch(root + path, { ...init, headers: { ...(init.headers ?? {}), authorization: `Bearer ${key}` } });
      const wait = Number(res.headers.get("retry-after"));
      if ((res.status === 429 || res.status === 503) && retry && attempt <= 3) {
        await sleep(Math.min(Number.isFinite(wait) && wait > 0 ? wait : 30, 300) * 1000);
        continue;
      }
      if (res.ok) return res;
      const body = await res.json().catch(() => ({}));
      throw new ApiError(res.status, body.error ?? "http_" + res.status, body.message ?? res.statusText, Number.isFinite(wait) && wait > 0 ? wait : null);
    }
  }

  const api = {
    /** Отправить файл. Повтор с тем же `externalRef` и файлом: та же планировка (`repeated: true`), планировка из лимита не тратится. */
    async sendPlan({ file, fileName = "plan", externalRef, listing }) {
      const fd = new FormData();
      fd.append("externalRef", externalRef);
      if (listing) fd.append("listing", listing);
      fd.append("file", file instanceof Blob ? file : new Blob([file]), fileName);
      const res = await call("/plans", { method: "POST", body: fd });
      return { ...(await res.json()), repeated: res.status === 200 };
    },
    async getPlan(id) {
      return (await call(`/plans/${encodeURIComponent(id)}`)).json();
    },
    /** Ждать `ready` / `failed` / `expired`: опрос раз в `everySec` секунд, не дольше `maxMin` минут. Основной путь это сообщения (вебхук). */
    async waitPlan(id, { everySec = 30, maxMin = 60, onStatus = () => undefined } = {}) {
      const until = Date.now() + maxMin * 60_000;
      for (;;) {
        const p = await api.getPlan(id);
        onStatus(p);
        if (FINAL.has(p.status)) return p;
        if (Date.now() > until) throw new Error(`планировка ${id}: не готова за ${maxMin} мин (статус ${p.status})`);
        await sleep(everySec * 1000);
      }
    },
    /** Чертёж: `json` это объект, `svg` это текст картинки. */
    async getVector(id, format = "json") {
      const res = await call(`/plans/${encodeURIComponent(id)}/vector?format=${format}`);
      return format === "svg" ? res.text() : res.json();
    },
    async getLimit() {
      return (await call("/limit")).json();
    },
    /** Проба связи: скачать `mb` МБ (1 или 15) и сверить SHA-256. Если данные не идут `stallSec` секунд, будет ошибка с числом полученных КБ. */
    async probaDown(mb, { stallSec = 30 } = {}) {
      const t0 = Date.now();
      const ctl = new AbortController();
      let got = 0;
      let timer;
      const arm = () => {
        clearTimeout(timer);
        timer = setTimeout(() => ctl.abort(), stallSec * 1000);
      };
      arm();
      try {
        const res = await call(`/proba?mb=${mb}`, { signal: ctl.signal }, false);
        const h = createHash("sha256");
        for await (const chunk of res.body) {
          got += chunk.length;
          h.update(chunk);
          arm();
        }
        const ok = got === mb * MB && h.digest("hex") === res.headers.get("x-proba-sha256");
        return { dir: "down", mb, bytes: got, ok, ms: Date.now() - t0 };
      } catch (e) {
        if (e instanceof ApiError) throw e;
        throw new Error(`↓${mb} МБ: данные перестали идти на ${Math.round(got / 1024)} КБ`);
      } finally {
        clearTimeout(timer);
      }
    },
    /** Проба связи: отправить `mb` МБ случайных байт и сверить SHA-256 в ответе. Не ушло за `timeoutSec` секунд: ошибка. */
    async probaUp(mb, { timeoutSec = 600 } = {}) {
      const body = randomBytes(mb * MB);
      const want = createHash("sha256").update(body).digest("hex");
      const t0 = Date.now();
      try {
        const res = await call("/proba", { method: "POST", body, headers: { "content-type": "application/octet-stream" },
          signal: AbortSignal.timeout(timeoutSec * 1000) }, false);
        const r = await res.json();
        return { dir: "up", mb, bytes: r.bytes, ok: r.bytes === body.length && r.sha256 === want, ms: Date.now() - t0 };
      } catch (e) {
        if (e instanceof ApiError) throw e;
        throw new Error(`↑${mb} МБ: не ушло за ${timeoutSec} с`);
      }
    },
    /** Попросить пробное сообщение `ping` на ваш адрес: `{ eventId }` совпадает с `webhook-id`. */
    async ping() {
      return (await call("/ping", { method: "POST" })).json();
    },
  };
  return api;
}

function header(headers, name) {
  if (typeof headers?.get === "function") return headers.get(name);
  const v = headers?.[name] ?? headers?.[name.toLowerCase()];
  return Array.isArray(v) ? v[0] : v ?? null;
}

/**
 * Проверка сообщения (Standard Webhooks). `body` это СЫРОЕ тело строкой, как пришло. `secret` это `whsec_…` (или список при смене секрета).
 * Возвращает разобранное сообщение `{ type, timestamp, data }` и его номер `id`. Если подпись не сошлась или время старше `toleranceSec`, будет ошибка.
 */
export function verifyWebhook({ secret, headers, body, toleranceSec = 300, now = Date.now() }) {
  const id = header(headers, "webhook-id");
  const ts = header(headers, "webhook-timestamp");
  const sig = header(headers, "webhook-signature");
  if (!id || !ts || !sig) throw new Error("нет заголовков webhook-id / webhook-timestamp / webhook-signature");
  if (!/^\d+$/.test(ts) || Math.abs(now / 1000 - Number(ts)) > toleranceSec) throw new Error("время сообщения вне окна");
  const given = sig.split(" ").map((s) => s.split(",")).filter(([v, s]) => v === "v1" && s).map(([, s]) => Buffer.from(s, "base64"));
  for (const sec of Array.isArray(secret) ? secret : [secret]) {
    const key = Buffer.from(String(sec).replace(/^whsec_/, ""), "base64");
    const want = createHmac("sha256", key).update(`${id}.${ts}.${body}`).digest();
    if (given.some((g) => g.length === want.length && timingSafeEqual(g, want))) return { id, ...JSON.parse(body) };
  }
  throw new Error("подпись не сошлась");
}

/**
 * Приём сообщений: проверяет подпись, отвечает `204` сразу, дубли (тот же `webhook-id`) отбрасывает, потом зовёт `onEvent(сообщение)`.
 * Номера принятых лежат в памяти, в рабочей программе храните их в своей базе. Если подпись не сошлась, ответ `401`.
 */
export function webhookServer({ secret, onEvent, seen = new Set() }) {
  return createServer((req, res) => {
    if (req.method !== "POST") return res.writeHead(405).end();
    const parts = [];
    let size = 0;
    req.on("data", (c) => {
      size += c.length;
      if (size > 1_000_000) req.destroy();
      else parts.push(c);
    });
    req.on("end", () => {
      let ev;
      try {
        ev = verifyWebhook({ secret, headers: req.headers, body: Buffer.concat(parts).toString("utf8") });
      } catch {
        return res.writeHead(401).end();
      }
      res.writeHead(204).end();
      if (seen.has(ev.id)) return;
      seen.add(ev.id);
      Promise.resolve().then(() => onEvent(ev)).catch((e) => console.error("обработка сообщения:", e));
    });
  });
}

async function main([cmd, ...args]) {
  if (cmd === "webhooks") {
    const secret = process.env.REMONTLAB_WEBHOOK_SECRET;
    if (!secret) throw new Error("нужен REMONTLAB_WEBHOOK_SECRET");
    const port = Number(args[0] ?? 8080);
    const show = (ev) => ev.type === "ping"
      ? `пробное сообщение ${ev.id} дошло через ${Math.round((Date.now() - Date.parse(ev.timestamp)) / 1000)} с`
      : JSON.stringify(ev);
    webhookServer({ secret, onEvent: (ev) => console.log(show(ev)) }).listen(port, () => console.log(`жду сообщения на :${port}`));
    return;
  }
  const api = client();
  if (cmd === "send") {
    const [file, externalRef, listing] = args;
    if (!file || !externalRef) throw new Error("node primer.mjs send <файл> <externalRef> [текст объявления]");
    const r = await api.sendPlan({ file: await readFile(file), fileName: basename(file), externalRef, listing });
    console.log(JSON.stringify(r));
  } else if (cmd === "status") {
    console.log(JSON.stringify(await api.getPlan(args[0])));
  } else if (cmd === "wait") {
    const p = await api.waitPlan(args[0], { onStatus: (s) => console.error(new Date().toISOString(), s.status) });
    console.log(JSON.stringify(p));
  } else if (cmd === "vector") {
    const [id, format = "json", out] = args;
    const v = await api.getVector(id, format);
    const text = format === "svg" ? v : JSON.stringify(v, null, 2);
    if (out) await writeFile(out, text);
    else console.log(text);
  } else if (cmd === "limit") {
    console.log(JSON.stringify(await api.getLimit()));
  } else if (cmd === "proba") {
    const rounds = Number(args[0] ?? 1);
    const everyMin = Number(args[1] ?? 10);
    let good = 0;
    for (let i = 1; i <= rounds; i++) {
      const parts = [];
      let fine = true;
      for (const [run, mb, arrow] of [[api.probaDown, 1, "↓"], [api.probaDown, 15, "↓"], [api.probaUp, 1, "↑"], [api.probaUp, 15, "↑"]]) {
        try {
          const r = await run(mb);
          parts.push(`${arrow}${mb} МБ ${(r.ms / 1000).toFixed(1)} с ${r.ok ? "ok" : "НЕ СОШЛОСЬ"}`);
          fine &&= r.ok;
        } catch (e) {
          parts.push(e.message);
          fine = false;
        }
      }
      if (fine) good++;
      console.log(`${new Date().toISOString()} ${i}/${rounds} ${parts.join(" · ")}`);
      if (i < rounds) await pause(everyMin * 60_000);
    }
    console.log(`итог: ${good} из ${rounds} кругов без сбоев`);
    if (good < rounds) process.exitCode = 1;
  } else if (cmd === "ping") {
    console.log(JSON.stringify(await api.ping()));
  } else {
    console.log("команды: send, wait, status, vector, limit, webhooks, proba, ping (описание в начале файла)");
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main(process.argv.slice(2)).catch((e) => {
    console.error(e.message);
    process.exit(1);
  });
}
