#!/usr/bin/env node
// Пример программы для API планировок remont-lab v1 (инструкция — README.md рядом). Node.js 18+, без пакетов.
//
//   export REMONTLAB_API_BASE=https://<адрес API>/api/partner/v1
//   export REMONTLAB_API_KEY=rl_test_…
//   node primer.mjs send plan.pdf flat-1024 ["текст объявления"]   — отправить, ответ: номер планировки
//   node primer.mjs wait <id>                                       — ждать готовности (опрос раз в 30 с)
//   node primer.mjs status <id>                                     — статус
//   node primer.mjs vector <id> [json|svg] [файл]                   — чертёж (в файл или на экран)
//   node primer.mjs limit                                           — остаток генераций
//   REMONTLAB_WEBHOOK_SECRET=whsec_… node primer.mjs webhooks 8080  — принимать сообщения (за вашим https-прокси)
//
// Функции можно взять в свою программу: client(), verifyWebhook(), webhookServer().

import { createHmac, timingSafeEqual } from "node:crypto";
import { readFile, writeFile } from "node:fs/promises";
import { createServer } from "node:http";
import { basename } from "node:path";
import { pathToFileURL } from "node:url";

/** Ошибка API: `status` — код ответа, `code` — поле `error`, `retryAfterSec` — из `Retry-After`. */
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

/**
 * Клиент API. `base` — адрес API, `key` — ключ; `fetch` и `sleep` можно подменить (тесты).
 * `429`/`503` повторяет сам (до 3 раз, ждёт `Retry-After`, не больше 5 мин).
 */
export function client({ base = process.env.REMONTLAB_API_BASE, key = process.env.REMONTLAB_API_KEY, fetch: doFetch = globalThis.fetch, sleep = pause } = {}) {
  if (!base || !key) throw new Error("нужны REMONTLAB_API_BASE и REMONTLAB_API_KEY");
  const root = base.replace(/\/+$/, "");

  async function call(path, init = {}) {
    for (let attempt = 1; ; attempt++) {
      const res = await doFetch(root + path, { ...init, headers: { ...(init.headers ?? {}), authorization: `Bearer ${key}` } });
      const wait = Number(res.headers.get("retry-after"));
      if ((res.status === 429 || res.status === 503) && attempt <= 3) {
        await sleep(Math.min(Number.isFinite(wait) && wait > 0 ? wait : 30, 300) * 1000);
        continue;
      }
      if (res.ok) return res;
      const body = await res.json().catch(() => ({}));
      throw new ApiError(res.status, body.error ?? "http_" + res.status, body.message ?? res.statusText, Number.isFinite(wait) && wait > 0 ? wait : null);
    }
  }

  const api = {
    /** Отправить файл. Повтор с тем же `externalRef` и файлом — та же планировка (`repeated: true`), генерация не тратится. */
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
    /** Ждать `ready` / `failed` / `expired`: опрос раз в `everySec` секунд, не дольше `maxMin` минут. Основной путь — сообщения (вебхук). */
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
    /** Чертёж: `json` — объект, `svg` — текст картинки. */
    async getVector(id, format = "json") {
      const res = await call(`/plans/${encodeURIComponent(id)}/vector?format=${format}`);
      return format === "svg" ? res.text() : res.json();
    },
    async getLimit() {
      return (await call("/limit")).json();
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
 * Проверка сообщения (Standard Webhooks). `body` — СЫРОЕ тело строкой, как пришло. `secret` — `whsec_…` (или список при смене секрета).
 * Возвращает разобранное сообщение `{ type, timestamp, data }` и его номер `id`; подпись не сошлась или время старше `toleranceSec` — ошибка.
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
 * Номера принятых — в памяти; в боевой программе храните их в своей базе. Подпись не сошлась — `401`.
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
    webhookServer({ secret, onEvent: (ev) => console.log(JSON.stringify(ev)) }).listen(port, () => console.log(`жду сообщения на :${port}`));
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
  } else {
    console.log("команды: send, wait, status, vector, limit, webhooks — см. начало файла");
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main(process.argv.slice(2)).catch((e) => {
    console.error(e.message);
    process.exit(1);
  });
}
