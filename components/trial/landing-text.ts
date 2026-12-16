// Тексты лендинга `/try` на двух языках (план agent-trial-08, П). Английский — макет v3-en-final, согласованный владельцем
// (TG 420), слово в слово; русский — перевод того же смысла. С 16.12.2026 (владелец TG 5804) на /try остался один экран — только блок `hero`; остальные блоки
// (`how`, `cmp`, `example`, `waiting`, `faq`, `final`) на странице не показываются. Мебель — «из каталога», без перечня комнат.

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
    aiBadge: "AI visualisation, not a photo",
  },
  how: {
    h2: "How it works",
    steps: [["Upload the plan", "PDF or photo."], ["We build the 3D", "We flag sizes we can't confirm."],
      ["We furnish it", "From our catalogue, with prices."], ["Send the link", "It opens in the browser."]] as Pair[],
  },
  cmp: {
    h2: "Minutes, not days", old: "Made-to-order 3D",
    rows: [["First result", "Often quoted as 24 to 48 hours", "Minutes"], ["To get started", "Quote, call, brief", "Upload a plan"],
      ["Furniture", "Chosen by the studio", "With prices"], ["Buyers get", "Still images or an app", "A browser link"]] as (readonly [string, string, string])[],
    foot: "Studio timings: from their own websites, November 2026.",
  },
  example: {
    h2: "What you get for each listing", flat: "2-bed · 77.2 m²", alt: "Living room, AI image",
    room: "Living room · 14.4 m²", sum: "12 items · guide total £2,091",
    items: [["Three-seat sofa, grey fabric", "sofa"], ["Coffee table, walnut effect", "coffee table"], ["Floor lamp, white", "lighting"],
      ["TV unit, oak and grey", "storage"]] as Pair[],
    gets: [
      { title: "Two links", p: [["Yours:", "see it as your client will."], ["For buyers:", "starts with a style quiz."]] as Pair[] },
      { title: "Easy to share", p: [["", "Into the listing, an email or WhatsApp."]] as Pair[] },
      { title: "AI images are labelled", p: [["", "Even when downloaded."]] as Pair[] },
      { title: "Furniture with prices", p: [["", "The same pieces as in the tour."]] as Pair[] },
    ],
  },
  waiting: {
    h2: "While we finish the tour", lead: "The 3D opens first, furniture and the image follow.",
    // названия шагов образца — из `lib/trial/steps.ts:ETAZHI_TITLES` (один источник с экраном /try/<id>); здесь только подписи под ними
    subs: { received: "floorplan-flat-215.pdf" },
    note: "Times vary by floor plan", ready: "Your links are ready", open: "Open your link", buyer: "Buyer link",
    phTitle: "AI image loading…", phText: "it'll appear here",
    mailTitle: "Rather not wait?", mailText: "We'll email you the links.", mailPh: "you@agency.co.uk", mailLabel: "Email", mailBtn: "Email me",
  },
  faq: {
    h2: "Questions agents ask",
    items: [
      ["How accurate are the sizes?", "From the plan and your measurements. Sizes we're unsure of are flagged. Not for measuring."],
      ["What furniture is shown?", "From our catalogue, priced in pounds. Styles can be switched."],
      // срок — владелец 10.11 (TG 744): план и тур живут 30 дней, в этот срок план можно поправить (`lib/trial/config.ts:trialFileHours`);
      // загруженный файл видит только агент по своей ссылке `?k=` (T-20261112-52, `lib/trial/tour-source.ts`), покупатель его не видит
      ["What happens to my floor plan?", "We keep your plan and tour for 30 days, so you can correct the plan. " +
        "Only you see the uploaded file, through your agent link. Buyers don't."],
    ] as Pair[],
  },
  final: { h2: "Try it on your next listing", upload: "Upload a floor plan", example: "See an example" },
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
    aiBadge: "AI-визуализация, не фото",
  },
  how: {
    h2: "Как это работает",
    steps: [["Загрузите план", "PDF или фото."], ["Мы строим 3D", "Отмечаем размеры, в которых не уверены."],
      ["Расставляем мебель", "Из нашего каталога, с ценами."], ["Отправьте ссылку", "Открывается в браузере."]],
  },
  cmp: {
    h2: "Минуты, а не дни", old: "3D на заказ",
    rows: [["Первый результат", "Обычно обещают 24–48 часов", "Минуты"], ["Чтобы начать", "Смета, звонок, ТЗ", "Загрузить план"],
      ["Мебель", "Подбирает студия", "С ценами"], ["Покупатель получает", "Картинки или приложение", "Ссылку в браузере"]],
    foot: "Сроки студий — с их собственных сайтов, ноябрь 2026.",
  },
  example: {
    h2: "Что вы получаете для каждого объявления", flat: "2 спальни · 77,2 м²", alt: "Гостиная, AI-картинка",
    room: "Гостиная · 14,4 м²", sum: "12 предметов · ориентировочно 190 000 ₽",
    items: [["Диван трёхместный, серая ткань", "диван"], ["Журнальный столик под орех", "столик"], ["Торшер, белый", "свет"],
      ["ТВ-тумба, дуб и серый", "хранение"]],
    gets: [
      { title: "Две ссылки", p: [["Ваша:", "посмотреть так, как увидит клиент."], ["Для покупателей:", "начинается с опроса о стиле."]] },
      { title: "Легко поделиться", p: [["", "В объявление, письмо или WhatsApp."]] },
      { title: "AI-картинки подписаны", p: [["", "Даже после скачивания."]] },
      { title: "Мебель с ценами", p: [["", "Те же предметы, что в туре."]] },
    ],
  },
  waiting: {
    h2: "Пока мы доделываем тур", lead: "Сначала откроется 3D, мебель и картинка появятся следом.",
    subs: { received: "floorplan-flat-215.pdf" },
    note: "Время зависит от плана", ready: "Ваши ссылки готовы", open: "Открыть вашу ссылку", buyer: "Ссылка для покупателя",
    phTitle: "AI-картинка загружается…", phText: "появится здесь",
    mailTitle: "Не хотите ждать?", mailText: "Пришлём ссылки на почту.", mailPh: "you@agency.ru", mailLabel: "Почта", mailBtn: "Прислать",
  },
  faq: {
    h2: "Что спрашивают агенты",
    items: [
      ["Насколько точны размеры?", "По плану и вашим замерам. Размеры, в которых мы не уверены, отмечены. Не для обмеров."],
      ["Какая мебель показана?", "Из нашего каталога, с ценами в рублях. Стиль можно сменить."],
      ["Что будет с моим планом?", "План и тур храним 30 дней: в это время план можно поправить. " +
        "Загруженный файл видит только агент по своей ссылке, покупатель его не видит."],
    ],
  },
  final: { h2: "Попробуйте на следующем объявлении", upload: "Загрузить план", example: "Посмотреть пример" },
};

export const landingText = (lang: TrialLang): LandingText => (lang === "ru" ? ru : en);
