// Z130 · стенд: приёмник сообщений партнёрского API (`plan.ready`, `ping`) ВНУТРИ закрытой сети стенда. Запускается ВНУТРИ контейнера app
// (`stend.sh exec app node …`, лист sudo-z130-vebhuk-stenda.sh): наружу не слушает (контейнер в сети internal без выхода), в код сайта не входит.
// Зачем. Приложение стенда не выходит наружу, поэтому настоящий внешний адрес сообщениям недоступен; адрес `https://app:8443/…` разрешён строкой
// PARTNER_WEBHOOK_INTERNAL_ALLOW=app:8443 (только стенд), сертификат — самоподписанный, он же в NODE_EXTRA_CA_CERTS приложения.
// Что делает. (1) слушает https на PORT и пишет по строке JSON на каждое сообщение: время, путь, заголовки webhook-id/-timestamp/-signature, тело;
// отвечает 204. Подпись сверяет тот, кто читает журнал (секрет `whsec_…` показан партнёру один раз и сюда не передаётся). (2) раз в FLUSH_S секунд зовёт
// доставку сообщений сайта (`/api/internal/signals/flush` с INTERNAL_API_TOKEN из окружения app): на стенде нет таймера сигналов, без этого сообщение не уйдёт.
// Сам заканчивает работу через MINUTES минут (по умолчанию 60): остановка не нужна. Секретов не печатает.

import https from "node:https";
import http from "node:http";
import fs from "node:fs";

const DIR = process.env.SINK_DIR || "/app/data/trial/z130-sink";
const PORT = Number(process.env.SINK_PORT || 8443);
const MINUTES = Number(process.env.SINK_MINUTES || 60);
const FLUSH_S = Number(process.env.SINK_FLUSH_S || 15);
const LOG = `${DIR}/log.jsonl`;
const TOKEN = process.env.INTERNAL_API_TOKEN || "";

const note = (o) => fs.appendFileSync(LOG, JSON.stringify({ t: new Date().toISOString(), ...o }) + "\n");

const server = https.createServer({ key: fs.readFileSync(`${DIR}/key.pem`), cert: fs.readFileSync(`${DIR}/cert.pem`) }, (req, res) => {
  const chunks = [];
  let n = 0;
  req.on("data", (c) => {
    n += c.length;
    if (n <= 256 * 1024) chunks.push(c);
  });
  req.on("end", () => {
    const h = req.headers;
    note({ ev: "msg", method: req.method, url: req.url, id: h["webhook-id"] || null, ts: h["webhook-timestamp"] || null, sig: h["webhook-signature"] || null,
      ctype: h["content-type"] || null, bytes: n, body: Buffer.concat(chunks).toString("utf8") });
    res.writeHead(204).end();
  });
});
server.listen(PORT, "0.0.0.0", () => note({ ev: "start", port: PORT, minutes: MINUTES, flush: Boolean(TOKEN) }));

let flushing = false;
const flush = () => {
  if (!TOKEN || flushing) return;
  flushing = true;
  const r = http.request({ host: "127.0.0.1", port: 3000, path: "/api/internal/signals/flush", method: "POST", headers: { "x-internal-token": TOKEN }, timeout: 20000 }, (res) => {
    let b = "";
    res.on("data", (c) => (b += c));
    res.on("end", () => {
      flushing = false;
      try {
        const j = JSON.parse(b);
        if (j.partner && (j.partner.sent || j.partner.retried || j.partner.failed)) note({ ev: "flush", partner: j.partner });
      } catch {
        note({ ev: "flush-err", status: res.statusCode });
      }
    });
  });
  r.on("error", (e) => { flushing = false; note({ ev: "flush-err", error: String(e.message).slice(0, 80) }); });
  r.on("timeout", () => r.destroy());
  r.end();
};
const timer = setInterval(flush, FLUSH_S * 1000);
flush();
setTimeout(() => { note({ ev: "stop" }); clearInterval(timer); server.close(); setTimeout(() => process.exit(0), 500); }, MINUTES * 60 * 1000);
