// Тексты экрана `/try` на двух языках (план agent-trial-08, П). С 16.12.2026 (владелец TG 5804) на /try один экран по макету
// «просто»: заголовок, фраза, загрузка, «Построить 3D», пример, свёрнутое «Как это работает». Прежние блоки длинного лендинга
// (сравнение, пример, образец ожидания, вопросы, финал) и их тексты убраны. Мебель — «из каталога», без перечня комнат.

import type { TrialLang } from "@/lib/trial/i18n";

type Pair = readonly [string, string];

const en = {
  hero: {
    h1: "Your floor plan in 3D in minutes",
    lead: "Upload a plan and get a link to a furnished 3D tour",
    example: "See an example →",
    howTitle: "How it works", howLine: "plan → 3D → furniture → link",
    howSteps: [["Upload the plan", "PDF or photo."], ["We build the 3D", "We flag sizes we can't confirm."],
      ["We furnish it", "From our catalogue, with prices."], ["Send the link", "It opens in the browser."]] as Pair[],
  },
};

export type LandingText = typeof en;

const ru: LandingText = {
  hero: {
    h1: "Ваш план в 3D за минуты",
    lead: "Загрузите план, получите ссылку на 3D-тур с мебелью",
    example: "Посмотреть пример →",
    howTitle: "Как это работает", howLine: "план → 3D → мебель → ссылка",
    howSteps: [["Загрузите план", "PDF или фото."], ["Мы строим 3D", "Отмечаем размеры, в которых не уверены."],
      ["Расставляем мебель", "Из нашего каталога, с ценами."], ["Отправьте ссылку", "Открывается в браузере."]],
  },
};

export const landingText = (lang: TrialLang): LandingText => (lang === "ru" ? ru : en);
