// Вход через Taucloud (T-20261223-taucloud, план `T-20261223-rf-dostup/plan-dostup-rf.md` § 0): посетитель приходит НЕ напрямую, а через узел Taucloud
// (список адресов узлов — https://www.taucloud.ru/api/ips-v4; копия с датой снятия — `caddy/taucloud-nodes.txt`, свежий — `python3 tools/ops/taucloud.py uzly`).
// Узел расшифровывает TLS и передаёт запрос дальше; без доверия к узлу Caddy ЗАМЕНЯЕТ `X-Forwarded-For` адресом узла, и лимитер видит «одного человека на всю Россию».
//
// ВЫКЛЮЧАТЕЛЬ — `TAUCLOUD_REAL_IP=1` (по умолчанию выключено: `clientIp` работает ровно как раньше, лимиты по адресу не меняются).
// Параметры (окружение приложения; список узлов один и тот же у Caddy и у приложения, через пробел или запятую):
//   TAUCLOUD_NODES        — адреса/сети узлов Taucloud (IPv4, `a.b.c.d` или `a.b.c.d/n`). Пусто — узлов нет, выключатель ничего не меняет;
//   TAUCLOUD_NODE_FACTOR  — во сколько раз шире лимит «с адреса», если адрес всё же остался адресом узла (адреса человека нет). Как у SecRep: 80 → 4000, это ×50.
//
// От имени заголовка не зависим (решение директора 23.12: у Taucloud в открытых материалах оно не названо). Правило такое:
//   1. «Адрес соединения» — последний адрес в `X-Forwarded-For`: Caddy ВСЕГДА кладёт туда адрес, с которого пришло соединение (чужой заголовок заменяет, а от доверенных узлов дописывает в конец).
//   2. Соединение НЕ из сетей Taucloud — это и есть адрес человека; `X-Forwarded-For` (левее) и `X-Real-IP` игнорируются: подделать их снаружи нельзя.
//   3. Соединение из сети Taucloud — человек: справа налево по `X-Forwarded-For` первый адрес не из сетей Taucloud; нет такого — `X-Real-IP` (если это адрес и не узел);
//      нет и его — остаётся адрес узла (`viaNode`), лимит ×TAUCLOUD_NODE_FACTOR.
// Остаточный риск (проверить вживую при включении прокси): если узел не ставит ни `X-Forwarded-For`, ни свой `X-Real-IP`, а клиент прислал `X-Real-IP` сам — он пройдёт как адрес человека.
// Адреса в журнал не пишем.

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
/** Похоже на адрес (IPv4 или IPv6), а не на произвольную строку: заголовок приходит от клиента, в ключ счёта пустое и мусор не берём. */
const looksLikeIp = (s: string): boolean => ipv4ToInt(s) !== null || (/^[0-9a-f:.]{2,45}$/i.test(s) && s.includes(":"));

/** Адрес человека при включённом выключателе: `null` — выключено, узлов нет или `X-Forwarded-For` нет вовсе (тогда работает прежний путь).
 *  `viaNode` — адрес остался адресом узла: человека определить нельзя. */
export function taucloudClient(h: Headers, env = process.env): { ip: string; viaNode: boolean } | null {
  if (!taucloudOn(env)) return null;
  const nodes = parseNodes(env.TAUCLOUD_NODES);
  if (nodes.length === 0) return null;
  const chain = list(h.get("x-forwarded-for"));
  if (chain.length === 0) return null;
  const peer = chain[chain.length - 1]!;
  if (!isNodeIp(peer, nodes)) return { ip: peer, viaNode: false }; // соединение не от узла: адрес соединения, заголовки не читаем
  for (let i = chain.length - 2; i >= 0; i--) {
    if (!isNodeIp(chain[i]!, nodes)) return { ip: chain[i]!, viaNode: false };
  }
  const real = (h.get("x-real-ip") ?? "").trim();
  if (real && looksLikeIp(real) && !isNodeIp(real, nodes)) return { ip: real, viaNode: false };
  return { ip: peer, viaNode: true };
}
