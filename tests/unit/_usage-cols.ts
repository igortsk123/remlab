// Z177-З: колонки автора и канала у `trial_jobs` создаёт и снимает ТОЛЬКО миграция зоны А (095) и ветка a3 (`is_test`); тесты зоны З их не трогают (решение директора Р1, 16:12:
// `drop column` посреди общего прогона ломает чужие тесты). Нет колонок — тесты, которым они нужны, пропускаются с понятной причиной; полностью проходят после слияния 095 и 094.
import type postgresT from "postgres";

export const NEED_COLS = ["created_by_staff_id", "source_channel", "is_test"] as const;

export async function haveJobCols(pg: postgresT.Sql): Promise<boolean> {
  const r = await pg`select column_name from information_schema.columns where table_schema = current_schema() and table_name = 'trial_jobs' and column_name = any(${[...NEED_COLS]})`;
  return r.length === NEED_COLS.length;
}
