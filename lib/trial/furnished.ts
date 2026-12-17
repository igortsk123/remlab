// Версия данных страницы с готовой мебелью (режим 2) — вынесено из `repo-confirm.ts`, чтобы `fon-save.ts` не зависел от него по кругу.

/** Версия данных режима 2 («мебель по ответу нейросети», `opus_mebel_tur.py`): мебель собрана для всех комнат (`complete`, значки на плане), ни одна комната не
 *  ждёт подтверждения или проверки. Версия «стены» (`awaiting_confirm`) и версии старого конвейера этого признака не имеют — идут прежним путём. */
export function furnishedVersion(bundle: unknown): boolean {
  const b = bundle as { trial?: { complete?: unknown; mebel_znachki?: unknown }; apartment_rooms?: { furniture_state?: unknown }[] } | null;
  if (!b?.trial || b.trial.mebel_znachki !== true || b.trial.complete !== true || !Array.isArray(b.apartment_rooms) || b.apartment_rooms.length === 0) return false;
  return b.apartment_rooms.every((r) => r.furniture_state !== "awaiting_confirm" && r.furniture_state !== "pending" && r.furniture_state !== "awaiting_check");
}
