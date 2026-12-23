// Вход через Taucloud (T-20261223-taucloud, план `T-20261223-rf-dostup/plan-dostup-rf.md` § 0): посетитель приходит НЕ напрямую, а через узел Taucloud
// (список адресов узлов — https://www.taucloud.ru/api/ips-v4, обновляют; копия на 23.12 — `caddy/taucloud-nodes.txt`). Узел расшифровывает TLS и передаёт запрос
// дальше; без доверия к узлу Caddy ЗАМЕНЯЕТ `X-Forwarded-For` адресом узла, и лимитер видит «одного человека на всю Россию».
//
// ВЫКЛЮЧАТЕЛЬ — `TAUCLOUD_REAL_IP=1` (по умолчанию выключено: `clientIp` работает ровно как раньше, лимиты по адресу не меняются).
// Параметры (все — окружение приложения; список узлов один и тот же у Caddy и у приложения, через пробел или запятую):
//   TAUCLOUD_NODES        — адреса/сети узлов Taucloud (IPv4, `a.b.c.d` или `a.b.c.d/n`). Пусто — узлов нет, выключатель ничего не меняет;
//   TAUCLOUD_IP_HEADER    — заголовок с адресом человека. По умолчанию `x-forwarded-for`. УТОЧНИТЬ: в открытых материалах Taucloud (23.12) имя заголовка в режиме
//                           terminate не названо — сказано только, что в режиме passthrough заголовка нет и адрес идёт по PROXY protocol на отдельном порту.
//                           Другой заголовок принимается ТОЛЬКО если запрос пришёл через узел (последний адрес в цепочке X-Forwarded-For — узел), иначе его мог выдумать кто угодно;
//   TAUCLOUD_NODE_FACTOR  — во сколько раз шире лимит «с адреса», если адрес всё же остался адресом узла (заголовка нет/сломан). Как у SecRep: 80 → 4000, это ×50.
//
// Как берётся адрес человека: цепочка `X-Forwarded-For` читается СПРАВА, адреса узлов Taucloud пропускаются, первый НЕ-узел — человек. Так выдуманный человеком
// левый конец цепочки («1.2.3.4, <он сам>, узел») ничего не даёт: берётся тот, кого видел узел, а не то, что написал клиент. Прямой запрос (не через узел): Caddy
// заменил заголовок адресом соединения — цепочка из одного не-узла, берётся он, как раньше. Адреса в журнал не пишем.

export type Net4 = { base: number; mask: number };

const V4 = /^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$/;

export function ipv4ToInt(raw: string): number | null {
  const s = raw.trim().replace(/^::ffff:/i, "");
  const m = V4.exec(s);
  if (!m) return null;
  let n = 0;
  for (let i = 1; i <= 4; i++) {
    const o = Number(m[i]);
    if (o > 255) return null;
    n = n * 256 + o;
  }
  return n;
}

/** Список узлов из окружения: пробел/запятая/перевод строки; негодное пропускается (лучше меньше доверия, чем ложное). */
export function parseNodes(raw: string | undefined): Net4[] {
  const out: Net4[] = [];
  for (const part of (raw ?? "").split(/[\s,]+/).filter(Boolean)) {
    const [a, len] = part.split("/");
    const ip = ipv4ToInt(a!);
    const bits = len === undefined ? 32 : /^\d{1,2}$/.test(len) ? Number(len) : -1;
    if (ip === null || bits < 0 || bits > 32) continue;
    const mask = bits === 0 ? 0 : (0xffffffff << (32 - bits)) >>> 0;
    out.push({ base: (ip & mask) >>> 0, mask });
  }
  return out;
}

export const taucloudOn = (env = process.env): boolean => env.TAUCLOUD_REAL_IP === "1";

export function isNodeIp(ip: string, nodes: Net4[]): boolean {
  const n = ipv4ToInt(ip);
  return n !== null && nodes.some((x) => ((n & x.mask) >>> 0) === x.base);
}

export function nodeFactor(env = process.env): number {
  const v = Number(env.TAUCLOUD_NODE_FACTOR);
  return Number.isFinite(v) && v >= 1 ? Math.floor(v) : 50;
}

const list = (v: string | null): string[] => (v ?? "").split(",").map((x) => x.trim()).filter(Boolean);

/** Адрес человека при включённом выключателе: `null` — выключено, узлов нет или адреса нет вовсе (тогда работает прежний путь).
 *  `viaNode` — адрес остался адресом узла (цепочка целиком из узлов): человека определить нельзя. */
export function taucloudClient(h: Headers, env = process.env): { ip: string; viaNode: boolean } | null {
  if (!taucloudOn(env)) return null;
  const nodes = parseNodes(env.TAUCLOUD_NODES);
  if (nodes.length === 0) return null;
  const chain = list(h.get("x-forwarded-for"));
  if (chain.length === 0) return null;
  const header = (env.TAUCLOUD_IP_HEADER ?? "x-forwarded-for").trim().toLowerCase() || "x-forwarded-for";
  if (header !== "x-forwarded-for") {
    // свой заголовок — только если запрос пришёл через узел
    const own = list(h.get(header))[0];
    if (own && isNodeIp(chain[chain.length - 1]!, nodes) && !isNodeIp(own, nodes)) return { ip: own, viaNode: false };
  }
  for (let i = chain.length - 1; i >= 0; i--) {
    if (!isNodeIp(chain[i]!, nodes)) return { ip: chain[i]!, viaNode: false };
  }
  return { ip: chain[0]!, viaNode: true };
}
