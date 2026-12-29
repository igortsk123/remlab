// Отбор кандидатов каталога конфигуратора — вынесен из build-catalogue.mjs, чтобы проверяться без сети и без демо (Z232).
//
// Индекс прода (`mesh-index.json`) НАКОПИТЕЛЬНЫЙ: модель, забракованная человеком после выкладки, из него не уходит. Поэтому каталог
// отсеивает по файлу `data/flat3d/mesh-rejected.json` (его пишет `tools/scout/mesh_rejected_export.py` — чтение базы, тот же запрос,
// что у демо). Нет файла, он битый, пустой или старше суток — сборка СТОП: без свежего списка каталог не собираем (слово Astra).

import { readFileSync } from "node:fs";

export const REJECTED_MAX_AGE_MS = 24 * 60 * 60 * 1000;
const HOW = "Обновить: ~/venvs/scout/bin/python tools/scout/mesh_rejected_export.py (чтение базы), затем собрать каталог заново.";

/** Прочитать список забракованных → Set<mesh_id>. Любая неполадка — Error с понятным текстом (сборка останавливается). */
export function loadRejected(path, now = Date.now(), maxAgeMs = REJECTED_MAX_AGE_MS) {
  let raw;
  try {
    raw = readFileSync(path, "utf8");
  } catch {
    throw new Error(`нет списка забракованных моделей ${path}. ${HOW}`);
  }
  let d;
  try {
    d = JSON.parse(raw);
  } catch {
    throw new Error(`список забракованных моделей ${path} не читается (битый JSON). ${HOW}`);
  }
  const at = Date.parse(d?.generatedAt);
  if (!Number.isFinite(at)) throw new Error(`в списке забракованных ${path} нет времени выгрузки (generatedAt). ${HOW}`);
  if (now - at > maxAgeMs) {
    const h = Math.round((now - at) / 3_600_000);
    throw new Error(`список забракованных моделей устарел: ему ${h} ч, допустимо не больше ${Math.round(maxAgeMs / 3_600_000)}. ${HOW}`);
  }
  if (!Array.isArray(d.ids) || d.ids.length === 0 || d.ids.length !== d.count) {
    throw new Error(`список забракованных ${path} пуст или не сходится со счётчиком (ids ${d.ids?.length ?? "нет"}, count ${d.count}). ${HOW}`);
  }
  return new Set(d.ids.map(String));
}

/** Из ленты берём только то, у чего есть модель на проде, она не забракована и есть честные габариты. */
export function candidates(feed, meshIndex, plan, rejected) {
  if (!(rejected instanceof Set)) throw new Error("candidates: список забракованных обязателен (Set mesh_id)");
  const seen = new Set();
  return feed
    .filter((p) => {
      const mid = p.msid || p.sid;
      if (!mid || !meshIndex[mid]) return false;
      if (rejected.has(mid)) return false;
      if (!(p.w > 0 && p.d > 0 && p.h > 0)) return false;
      if (p.w < plan.wRange[0] || p.w > plan.wRange[1]) return false;
      if (!p.price || p.price < 1000) return false;
      if (seen.has(mid)) return false;
      seen.add(mid);
      return true;
    })
    .sort((a, b) => a.price - b.price || String(a.sid).localeCompare(String(b.sid)));
}
