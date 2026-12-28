// Z177 · зона Г: переключатель входа. ОДНА функция на весь код — `lib/partner-api/switch.ts:tryLoginOn` (Astra, ответ 3 § 1; решение директора №2, п. 1):
// единственный переключатель входа `TRY_LOGIN`; `PARTNER_API` включает только `/api/partner/v1/**`. Здесь — только повторный экспорт, чтобы не менять места вызова.
export { tryLoginOn } from "@/lib/partner-api/switch";
