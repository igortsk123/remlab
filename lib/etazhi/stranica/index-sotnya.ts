// Вход скрипта «Доработать» для страницы сотни; собирает `tools/etazhi-stranica/sobrat.mjs --sotnya`.
// Сборщик подставляет `ETAZHI_PLAN_CSS` (правила классов рисунка плана) и `ETAZHI_STILI` (оформление, `dorabotka-sotni.css`).

import { zapustitSotnyu } from "@/lib/etazhi/stranica/sotnya";

declare const ETAZHI_PLAN_CSS: string;
declare const ETAZHI_STILI: string;

void zapustitSotnyu(ETAZHI_PLAN_CSS, ETAZHI_STILI);
