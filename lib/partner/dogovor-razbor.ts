// Разбор подписанного договора моделью (Z179): файл (PDF / JPEG / PNG) → «сырой» ответ → `razobrat` (проверки кодом) → предложение владельцу.
// Модель — Luna (`openai/gpt-6-luna`) через шлюз Vercel: PDF идёт файлом (часть `file`), фото — `image_url`; проба 28.12: ~0,0003 долл. за страницу.
// ВАЖНО: текст промпта (на русском) владелец ещё не одобрил — `PROMPT_RAZBORA = null`, боевой разбор выключен («razbor_off»). В код промпт попадёт
// только после его «да» (файл-черновик — remlab-logs/T-20261228-z179/prompt-razbora.txt). Вызов — БЕЗ трейса прогонов: текст договора в базу прогонов не пишем.

/** Согласованный промпт. `null` — не одобрен, боевой вызов отказывает. Ставится одной правкой после слова владельца. */
export const PROMPT_RAZBORA: string | null = null;

export const MODEL_RAZBORA = "openai/gpt-6-luna";
/** Цена модели за токен, долл. (шлюз, 28.12: вход 0,10 / выход 0,50 за 1 млн) — запасной расчёт, если шлюз не вернул `usage.cost`. */
export const CENA_VHOD = 0.1 / 1e6;
export const CENA_VYHOD = 0.5 / 1e6;
export const MAX_TOKENS_OTVETA = 1500;
export const SROK_MS = 60_000;

export type Fajl = { name: string; mime: "application/pdf" | "image/jpeg" | "image/png"; body: Buffer };
export type Otvet = { raw: unknown; model: string; tokensIn: number; tokensOut: number; costUsd: number };
/** Один вызов разбора. Тесты и «заглушка» подставляют свой; боевой — `razborCherezShlyuz`. */
export type Razbornik = (f: Fajl) => Promise<Otvet>;

/** Понятная причина отказа разбора: попадает в строку и на экран владельцу (без текста договора). */
export class RazborError extends Error {
  constructor(public readonly kod: "razbor_off" | "net_klyucha" | "shlyuz" | "ne_json" | "srok", message: string) {
    super(message);
  }
}

/** Боевой вызов: шлюз Vercel, `chat/completions`, ответ строго JSON. Промпт — аргумент, а не константа модуля: проверяется в тесте без одобренного текста. */
export async function razborCherezShlyuz(f: Fajl, prompt: string | null = PROMPT_RAZBORA, fetchFn: typeof fetch = fetch): Promise<Otvet> {
  if (!prompt) throw new RazborError("razbor_off", "Разбор договора ещё не включён: текст запроса к модели ждёт согласования владельцем.");
  const key = process.env.VERCEL_AI_GATEWAY_KEY;
  if (!key) throw new RazborError("net_klyucha", "Нет ключа шлюза (VERCEL_AI_GATEWAY_KEY).");
  const data = f.body.toString("base64");
  const chast = f.mime === "application/pdf"
    ? { type: "file", file: { filename: "dogovor.pdf", file_data: `data:application/pdf;base64,${data}` } }
    : { type: "image_url", image_url: { url: `data:${f.mime};base64,${data}` } };
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), SROK_MS);
  let j: { choices?: { message?: { content?: string | null } }[]; usage?: { prompt_tokens?: number; completion_tokens?: number; cost?: number }; model?: string };
  try {
    const r = await fetchFn("https://ai-gateway.vercel.sh/v1/chat/completions", {
      method: "POST",
      headers: { Authorization: `Bearer ${key}`, "Content-Type": "application/json" },
      body: JSON.stringify({
        model: MODEL_RAZBORA, temperature: 0, max_tokens: MAX_TOKENS_OTVETA, response_format: { type: "json_object" },
        messages: [{ role: "user", content: [{ type: "text", text: prompt }, chast] }],
      }),
      signal: ctl.signal,
    });
    if (!r.ok) throw new RazborError("shlyuz", `Шлюз ответил ${r.status}.`);   // тело ответа не пересказываем: в нём может быть кусок договора
    j = (await r.json()) as typeof j;
  } catch (e) {
    if (e instanceof RazborError) throw e;
    throw new RazborError(ctl.signal.aborted ? "srok" : "shlyuz", ctl.signal.aborted ? "Модель не ответила за минуту." : "Шлюз недоступен.");
  } finally {
    clearTimeout(timer);
  }
  const text = j.choices?.[0]?.message?.content ?? "";
  let raw: unknown;
  try {
    raw = JSON.parse(text);
  } catch {
    throw new RazborError("ne_json", "Модель ответила не в том виде. Попробуйте ещё раз или впишите договор руками.");
  }
  const tin = Math.max(0, Math.trunc(j.usage?.prompt_tokens ?? 0));
  const tout = Math.max(0, Math.trunc(j.usage?.completion_tokens ?? 0));
  const cost = typeof j.usage?.cost === "number" && j.usage.cost >= 0 ? j.usage.cost : tin * CENA_VHOD + tout * CENA_VYHOD;
  return { raw, model: j.model ?? MODEL_RAZBORA, tokensIn: tin, tokensOut: tout, costUsd: cost };
}

/**
 * Заглушка для REMLAB_FAKE_AI=1 (тесты, кадры): ответ по имени файла, ничего не отправляет. «bad» в имени — ИНН с неверной контрольной цифрой,
 * «unsigned» — подписи нет, «empty» — ничего не найдено, «boom» — сбой модели.
 */
export const razbornikZaglushka: Razbornik = async (f) => {
  const n = f.name.toLowerCase();
  if (n.includes("boom")) throw new RazborError("shlyuz", "Шлюз недоступен.");
  const ev = (value: string | null, stranica = 1) => ({ value, evidence: value ? `…${value}…` : null, stranica, uverennost: value ? "vysokaya" : "net" });
  const raw = n.includes("empty")
    ? { podpisan: "ne_vidno" }
    : {
        nomer: ev("РЛ-17/2026"), data: ev("2026-12-10"), nazvanie: ev("ООО «Северный дом»"),
        inn: ev(n.includes("bad") ? "7812345676" : "7812345675"), kpp: ev("781201001"), ogrn: ev("1127812345671"),
        adres: ev("191002, г. Санкт-Петербург, ул. Ломоносова, д. 5, оф. 12", 2),
        podpisant_dolzhnost: ev("Генеральный директор", 3), podpisant_fio: ev("Петров Пётр Петрович", 3),
        podpisan: n.includes("unsigned") ? "net" : "da",
      };
  return { raw, model: "zaglushka", tokensIn: 1800, tokensOut: 150, costUsd: 0.0003 };
};

/** Какой разбор звать по умолчанию: заглушка при REMLAB_FAKE_AI=1, иначе боевой (пока промпт не одобрен — он ответит `razbor_off`). */
export const razbornikPoUmolchaniyu = (): Razbornik => (process.env.REMLAB_FAKE_AI === "1" ? razbornikZaglushka : (f) => razborCherezShlyuz(f));
