// Телефон РФ для входа в кабинет: хранится как 11 цифр «7XXXXXXXXXX». Принимаем привычные записи: +7 (999) 123-45-67, +7 999 123-45-67, 8 999 123 45 67, 9991234567.

/** Нормализованный телефон или null, если это не российский мобильный/городской номер из 10 цифр после «7». */
export function normalizePhone(raw: unknown): string | null {
  if (typeof raw !== "string" || raw.length > 40) return null;
  let d = raw.replace(/\D/g, "");
  if (d.length === 10) d = `7${d}`;
  else if (d.length === 11 && d.startsWith("8")) d = `7${d.slice(1)}`;
  return /^7\d{10}$/.test(d) ? d : null;
}

/** «+7 999 123-45-67» из нормализованного номера (на экране; один вид везде — вход, админка, подсказки). */
export function formatPhone(p: string): string {
  const m = /^7(\d{3})(\d{3})(\d{2})(\d{2})$/.exec(p);
  return m ? `+7 ${m[1]} ${m[2]}-${m[3]}-${m[4]}` : p;
}

/** Телефон без середины для журнала и подсказок: «+7 999 ***-**-67». */
export function maskPhone(p: string): string {
  const m = /^7(\d{3})\d{3}\d{2}(\d{2})$/.exec(p);
  return m ? `+7 ${m[1]} ***-**-${m[2]}` : "***";
}

/** Подсказки поля «Телефон» при входе — те же слова, что на экране входа (`components/lk/LoginForm.tsx`, `TEXT.emptyPhone` / `TEXT.badPhone`). */
export const PHONE_HINT = {
  empty: "Введите номер телефона.",
  bad: "Проверьте номер: он должен быть вида +7 900 123-45-67.",
} as const;

/** Итог проверки текста из поля: либо нормализованный номер, либо понятная подсказка (пусто — одна, не номер — другая). */
export type PhoneCheck = { ok: true; phone: string } | { ok: false; problem: "empty" | "bad"; hint: string };

/** Проверка текста поля «Телефон»: пустое (и только пробелы) → «введите», непохожее на номер РФ → «проверьте», иначе номер в виде 7XXXXXXXXXX. */
export function checkPhoneInput(text: unknown): PhoneCheck {
  if (typeof text === "string" && text.trim() === "") return { ok: false, problem: "empty", hint: PHONE_HINT.empty };
  const phone = normalizePhone(text);
  return phone ? { ok: true, phone } : { ok: false, problem: "bad", hint: PHONE_HINT.bad };
}
