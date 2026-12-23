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

/** Самая короткая приставка сети узлов, которую принимаем (у Taucloud узлы — одиночные адреса; широкая сеть сделала бы «узлом» полмира). */
export const MIN_PREFIX = 8;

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
    if (ip === null || bits < MIN_PREFIX || bits > 32) continue; // `/0`…`/7` — все адреса «узлы», человек не определяется (приёмка r5, Ж1)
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
/** Настоящий IPv6 (без зоны `%…`): до 8 групп по 1–4 шестнадцатеричных знака, одно `::`, хвост допускается IPv4. «a:», «1:2» и прочие обрубки — нет (иначе ключ лимита можно плодить мусором). */
export function isIpv6(s: string): boolean {
  if (!/^[0-9a-f:.]+$/i.test(s) || !s.includes(":")) return false;
  let t = s;
  const last = t.lastIndexOf(":");
  const tail = t.slice(last + 1);
  if (tail.includes(".")) {
    if (ipv4ToInt(tail) === null) return false;
    t = t.slice(0, last + 1) + "0:0"; // IPv4-хвост занимает две группы
  }
  const dbl = t.split("::");
  if (dbl.length > 2) return false;
  const groups = (p: string) => (p === "" ? [] : p.split(":"));
  const all = [...groups(dbl[0]!), ...(dbl.length === 2 ? groups(dbl[1]!) : [])];
  if (!all.every((g) => /^[0-9a-f]{1,4}$/i.test(g))) return false;
  return dbl.length === 2 ? all.length <= 7 : all.length === 8;
}
/** Похоже на адрес (IPv4 или IPv6), а не на произвольную строку: заголовок приходит от клиента, в ключ счёта пустое и мусор не берём. */
const looksLikeIp = (s: string): boolean => ipv4ToInt(s) !== null || isIpv6(s);

/** Откуда брать адрес человека, когда соединение пришло от узла (`TAUCLOUD_IP_HEADER`; приёмка r5, В1):
 *  - `auto` (по умолчанию) — как сказал директор: ни от чего не зависим, читаем `X-Forwarded-For` справа и `X-Real-IP`. ОСТАТОЧНЫЙ РИСК: если узел не ставит ни то ни другое, клиент может подсунуть своё слева;
 *  - `xff` — только `X-Forwarded-For` (после живой пробы, если узел дописывает туда адрес человека); `X-Real-IP` не читается вовсе;
 *  - `real-ip` — только `X-Real-IP`, цепочка левее узла игнорируется целиком (после живой пробы, если узел пишет свой `X-Real-IP`, затирая клиентский).
 *  Незнакомое значение при включённом выключателе — адрес соединения (узла), а не первое значение цепочки (В3): лучше «все на адресе узла», чем подделка. */
export type IpMode = "auto" | "xff" | "real-ip";
export function ipMode(env = process.env): IpMode | null {
  const v = (env.TAUCLOUD_IP_HEADER ?? "").trim().toLowerCase();
  if (v === "" || v === "auto") return "auto";
  if (v === "xff" || v === "x-forwarded-for") return "xff";
  if (v === "real-ip" || v === "x-real-ip") return "real-ip";
  return null;
}

/** Адрес человека при включённом выключателе: `null` — выключено или нет `X-Forwarded-For` вовсе (тогда работает прежний путь). Включено, но нет узлов / режим незнаком /
 *  — адрес соединения, НЕ первое значение цепочки (В3). Негоден сам последний адрес (вызов мимо Caddy, ключ `ru:…`) — `null`, прежний путь.
 *  `viaNode` — адрес остался адресом узла: человека определить нельзя. Элементы цепочки, которые не похожи на адрес, пропускаются (приёмка r5, В2:
 *  иначе «мусор, узел» давал бы новый ключ лимита на каждый запрос). */
export function taucloudClient(h: Headers, env = process.env): { ip: string; viaNode: boolean } | null {
  if (!taucloudOn(env)) return null; // выключено — прежний путь, как до Taucloud
  const nodes = parseNodes(env.TAUCLOUD_NODES);
  const mode = ipMode(env);
  const chain = list(h.get("x-forwarded-for"));
  if (chain.length === 0) return null; // заголовка нет вовсе (в проде его всегда ставит Caddy) — прежний путь
  const peer = chain[chain.length - 1]!;
  if (!looksLikeIp(peer)) return null; // последний адрес ставит Caddy; негодный = вызов мимо Caddy (внутренний ключ `ru:…` и т.п.), клиент его не пришлёт — прежний путь
  // ВКЛЮЧЕНО, но настроено неверно (приёмка r5, В3): Caddy уже доверяет узлам, и «первое значение» цепочки — то, что прислал клиент. Прежний путь здесь открыл бы подделку,
  // поэтому берём адрес соединения (последний в цепочке — его ставит Caddy; за Taucloud это адрес узла), заголовки клиента не читаем.
  if (nodes.length === 0 || mode === null) return { ip: peer, viaNode: false };
  if (!isNodeIp(peer, nodes)) return { ip: peer, viaNode: false }; // соединение не от узла: адрес соединения, заголовки не читаем
  if (mode !== "real-ip") {
    for (let i = chain.length - 2; i >= 0; i--) {
      const c = chain[i]!;
      if (looksLikeIp(c) && !isNodeIp(c, nodes)) return { ip: c, viaNode: false };
    }
  }
  if (mode !== "xff") {
    const real = (h.get("x-real-ip") ?? "").trim();
    if (real && looksLikeIp(real) && !isNodeIp(real, nodes)) return { ip: real, viaNode: false };
  }
  return { ip: peer, viaNode: true };
}
