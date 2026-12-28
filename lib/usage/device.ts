// Грубый класс устройства по User-Agent (Z177, зона З). Сам заголовок нигде не сохраняется. Копия правила из Z149 (`modules/sends/visit.ts:deviceOf`):
// зона З не зависит от того, влита ли ветка Z149.

import type { Device } from "@/lib/usage/events";

export function deviceOf(ua: string | null | undefined): Device | null {
  const s = (ua ?? "").toLowerCase();
  if (!s) return null;
  if (/ipad|tablet|android(?!.*mobile)/.test(s)) return "tablet";
  if (/iphone|ipod|android|mobile|windows phone/.test(s)) return "mobile";
  return "desktop";
}
