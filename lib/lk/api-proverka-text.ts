// Фразы экрана «Проверка подключения» (Z177-n43), которые считаются из ответа API: остаток. Без зависимостей — их берут экран и тест.

/** 1 планировка, 2 планировки, 5 планировок, 21 планировка, 12 планировок. */
export function planirovok(n: number): string {
  const a = Math.abs(n) % 100, b = a % 10;
  if (a >= 11 && a <= 14) return "планировок";
  if (b === 1) return "планировка";
  if (b >= 2 && b <= 4) return "планировки";
  return "планировок";
}

/** «Остаток» из ответа GET /limit: `remaining` из `total` (всего пополнено). Если остаток больше «всего» (бывают ручные поправки владельца — они
 *  в «всего» не входят), «N из M» читалось бы как ошибка — тогда «Осталось N; всего пополнено M». */
export function limitText(b: { remaining?: unknown; total?: unknown; mode?: unknown }): string {
  const mode = `Режим: ${b.mode === "live" ? "рабочий" : "тестовый"}.`;
  if (typeof b.remaining !== "number") return `Остаток не пришёл. ${mode}`;
  const n = b.remaining, m = typeof b.total === "number" ? b.total : null;
  const left = n % 10 === 1 && n % 100 !== 11 ? "Осталась" : "Осталось";
  if (m !== null && n <= m) return `${left} ${n} ${planirovok(n)} из ${m}. ${mode}`;
  return `${left} ${n} ${planirovok(n)}${m !== null ? `; всего пополнено ${m}` : ""}. ${mode}`;
}
