// Вход скрипта «Доработать» для страницы этажей; собирает `tools/etazhi-stranica/sobrat.mjs`.
// Сборщик подставляет `ETAZHI_PLAN_CSS` (правила классов рисунка плана) и `ETAZHI_STILI` (оформление, `dorabotka.css`).

import { zapustit } from "@/lib/etazhi/stranica/glavnyj";

declare const ETAZHI_PLAN_CSS: string;
declare const ETAZHI_STILI: string;

void zapustit(ETAZHI_PLAN_CSS, ETAZHI_STILI);
