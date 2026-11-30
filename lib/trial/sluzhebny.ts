// Кнопка «Служебный режим» на итоговой странице /try (владелец 30.11, TG 2363: «сейчас только я трай пользуюсь — кнопку на итоговой странице
// „служебный режим“ сделай, по нажатию он включается; потом попрошу просто кнопку убрать»). Нажатие → серверная ручка
// `/api/trial/<id>/sluzhebny` отвечает 302 на страницу проверки владельца со СЕРВЕРНЫМ ключом `TRIAL_OWN_KEY`: в код страницы и в git ключ не попадает.
// ОДИН выключатель — `SLUZHEBNY_KNOPKA` ниже: им пользуются и кнопка (`TrialResult`), и ручка. «Просто убрать кнопку» = `false` здесь (кнопки нет, ручка 404).
// Без Node-импортов: файл идёт и в браузерный пакет.

import { checkHref, okEditKey, okOwnerKey } from "@/lib/trial/owner-check";

/** ВКЛ по слову владельца (30.11, TG 2363). `false` — кнопки нет и ручка отвечает 404. */
export const SLUZHEBNY_KNOPKA = true;

/** Адрес ручки; ключ правки `k` (если есть) едет дальше на страницу проверки — к туру и листу. */
export const sluzhebnyHref = (id: string, k?: string | null): string => `/api/trial/${encodeURIComponent(id)}/sluzhebny${okEditKey(k) ? `?k=${k}` : ""}`;

/** Показывать кнопку: путь Этажей, ключа владельца в адресе нет (с ним — страница проверки и так открыта), выключатель включён. */
export const sluzhebnyVisible = (reader: string, o: unknown, on: boolean = SLUZHEBNY_KNOPKA): boolean => on && reader === "etazhi" && !okOwnerKey(o);

/** Куда вести ручке: страница проверки с серверным ключом; выключатель выкл или ключа на сервере нет / он короче 32 знаков — null (ручка 404). */
export function sluzhebnyTarget(id: string, k: string | null | undefined, env: NodeJS.ProcessEnv = process.env, on: boolean = SLUZHEBNY_KNOPKA): string | null {
  const key = env.TRIAL_OWN_KEY?.trim();
  return on && okOwnerKey(key) ? checkHref(id, key, k) : null;
}
