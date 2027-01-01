// Приём событий покупателя и агента (Z177, зона З; kontrakt-z.md § 3). Покупатель анонимный: ни IP, ни User-Agent не пишем — из заголовка берётся
// только класс устройства. Пишем лишь при включённом выключателе `USAGE_BUYER_TRACK` и только для открытого покупателю тура.

import { z } from "zod";
import { editKeyMatches } from "@/lib/trial/edit-key";
import { TOKEN_RE } from "@/lib/token";
import { deviceOf } from "@/lib/usage/device";
import { usageEvent, usageStats } from "@/lib/usage/emit";
import { ACTIVE_GRACE_SEC, AGENT_EV, BUYER_EV, MAX_ACTIVE_SEC, MAX_ROWS_PER_VISIT } from "@/lib/usage/events";
import { usageStore } from "@/lib/usage/store";

type Env = Record<string, string | undefined>;

/** `USAGE_BUYER_TRACK`: пусто — выкл.; `all` — для всех заданий; иначе список id компаний через запятую (задание без компании — только при `all`). */
export function buyerTrackOn(partnerId: string | null, env: Env = process.env): boolean {
  const v = (env.USAGE_BUYER_TRACK ?? "").trim();
  if (!v) return false;
  if (v === "all") return true;
  return !!partnerId && v.split(",").map((s) => s.trim()).includes(partnerId);
}

const id = z.string().regex(/^[A-Za-z0-9_.:-]{1,64}$/);
export const buyerIn = z.object({
  job: z.string().regex(TOKEN_RE),
  sid: z.string().regex(/^[A-Za-z0-9_-]{8,24}$/),
  ev: z.enum(Object.keys(BUYER_EV) as [string, ...string[]]),
  room: z.string().regex(/^[A-Za-z0-9_.:-]{1,40}$/).optional(),
  item: id.optional(), from: id.optional(),
  /** Замена сделана самой системой (автоподбор при пересборке), не покупателем: в покупательские показатели не идёт (Z4281, план Астры № 3, § 2). */
  auto: z.boolean().optional(),
  n: z.number().int().min(0).max(999).optional(),
  activeSec: z.number().min(0).optional(),
  lang: z.string().regex(/^[a-z]{2}(-[A-Za-z]{2})?$/).optional(),
  host: z.string().regex(/^[a-z0-9]([a-z0-9.-]{0,78}[a-z0-9])?$/).optional(),
});
export type BuyerIn = z.infer<typeof buyerIn>;
export const agentIn = z.object({ job: z.string().regex(TOKEN_RE), k: z.string().regex(TOKEN_RE), ev: z.enum(Object.keys(AGENT_EV) as [string, ...string[]]) });

export type Recorded = "written" | "skipped";

/** Одно событие покупателя. Любое «нет» (выключено, нет задания, тур закрыт, потолок визита, не хватает полей) — молча `skipped`: наружу всегда 204. */
export async function recordBuyer(b: BuyerIn, ua: string | null, now = new Date(), env: Env = process.env): Promise<Recorded> {
  if (!(env.USAGE_BUYER_TRACK ?? "").trim()) return "skipped";
  const store = usageStore();
  const job = await store.job(b.job);
  if (!job || !job.open || !buyerTrackOn(job.partnerId, env)) return "skipped";
  const name = BUYER_EV[b.ev]!;
  if (name === "product.replace" && b.auto) return "skipped";   // автозамена — не действие покупателя
  const visit = await store.visit(b.job, b.sid);
  if (visit.rows >= MAX_ROWS_PER_VISIT) return "skipped";
  const detail: Record<string, unknown> = {};
  let roomKey: string | null = null, itemId: string | null = null;
  if (name === "buyer.open" && b.lang) detail.lang = b.lang;
  if (name === "buyer.pulse") {
    if (b.activeSec === undefined) return "skipped";
    const real = visit.firstAt ? Math.max(0, Math.floor((now.getTime() - visit.firstAt.getTime()) / 1000)) + ACTIVE_GRACE_SEC : MAX_ACTIVE_SEC;
    detail.activeSec = Math.max(0, Math.min(Math.floor(b.activeSec), MAX_ACTIVE_SEC, real));
  }
  if (name === "buyer.room_view" || name === "buyer.photo_view") { if (!b.room) return "skipped"; roomKey = b.room; }
  if (name === "buyer.photo_view" && b.n !== undefined) detail.n = b.n;
  if (name === "product.open" || name === "product.replace" || name === "shop.click") { if (!b.item) return "skipped"; itemId = b.item; }
  if (name === "product.open" && b.room) roomKey = b.room;   // карточку открыли в этой комнате (план Астры: «itemId, комната, время»)
  if (name === "product.replace" && b.from) detail.from = b.from;
  if (name === "shop.click") { if (!b.host) return "skipped"; detail.host = b.host; }
  const before = usageStats.failed;
  await usageEvent(name, { jobId: b.job, sid: b.sid, roomKey, itemId, device: deviceOf(ua), channel: "buyer", partnerId: job.partnerId, staffId: job.staffId, isTest: job.isTest, detail, at: now });
  return usageStats.failed > before ? "skipped" : "written";
}

export type AgentResult = 204 | 403 | 404 | 410;

/** Событие агента (ключ задания `k`, как у `rebuild-status`): чужой ключ — 403, нет задания — 404, срок вышел — 410. Автор — из задания. */
export async function recordAgent(a: z.infer<typeof agentIn>, now = new Date()): Promise<AgentResult> {
  const job = await usageStore().job(a.job);
  if (!job) return 404;
  if (job.status === "expired") return 410;
  if (!editKeyMatches(a.k, job.editKeyHash)) return 403;
  await usageEvent(AGENT_EV[a.ev]!, { jobId: a.job, at: now });
  return 204;
}
