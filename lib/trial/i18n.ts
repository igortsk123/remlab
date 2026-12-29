// Язык страниц пробы `/try*` (план agent-trial-08, задача П; владелец 09.11, TG 486–488): русский и английский.
// Выбор — как у живого `/demo` (`tools/scout/flat215-demo/index.html`, `LANG`): `?lang=ru|en` → сохранённый выбор
// (`localStorage['remlab-lang']`, тот же ключ) → язык браузера (у нас — заголовок Accept-Language) → браузер языка не сообщил — русский (рынок РФ первым,
// директор 28.12, DEF-2812-003); сообщил только неизвестные языки — английский.
// Сохранённый выбор сервер не видит: его проверяет ранний скрипт оболочки (`components/trial/TryShell.tsx`).
// Здесь же — все строки формы, ожидания и лендинга; тексты шагов и ошибок берёт `lib/trial/steps.ts`.

export type TrialLang = "ru" | "en";
export const TRIAL_LANGS: readonly (readonly [TrialLang, string])[] = [["ru", "Русский"], ["en", "English"]];
export const LANG_KEY = "remlab-lang";
/** Язык по умолчанию — когда браузер языка не сообщил (рынок РФ первым; директор 28.12, DEF-2812-003). */
export const MARKET_LANG: TrialLang = "ru";
/** Браузер сообщил языки, но ни одного из наших (de, fr…): английский понятнее всего. */
export const FOREIGN_LANG: TrialLang = "en";

export function parseLang(v: unknown): TrialLang | null {
  return v === "ru" || v === "en" ? v : null;
}

/** Первый поддерживаемый язык из Accept-Language (по весу q, при равном — по порядку); заголовка нет или он пуст — язык по умолчанию (русский); только чужие — английский. */
export function langFromAccept(header: string | null | undefined): TrialLang {
  const want = (header ?? "").split(",").map((part, i) => {
    const [tag = "", ...params] = part.trim().split(";");
    const q = params.map((p) => p.trim()).find((p) => p.startsWith("q="));
    return { code: tag.trim().slice(0, 2).toLowerCase(), q: q ? Number(q.slice(2)) || 0 : 1, i };
  }).filter((x) => x.code && x.q > 0).sort((a, b) => b.q - a.q || a.i - b.i);
  for (const w of want) { const l = parseLang(w.code); if (l) return l; }
  return (header ?? "").trim() ? FOREIGN_LANG : MARKET_LANG;
}

/** Адрес с языком: остальное (путь, другие параметры, якорь) сохраняется. */
export function withLang(href: string, lang: TrialLang): string {
  const [beforeHash = "", hash] = href.split("#", 2);
  const [path = "", query = ""] = beforeHash.split("?", 2);
  const q = new URLSearchParams(query);
  q.set("lang", lang);
  return `${path}?${q.toString()}${hash !== undefined ? `#${hash}` : ""}`;
}

/** Тур задания (`/try/<id>/tour/` — страница `/demo` под план, план agent-trial-08) на выбранном языке. */
/** `k` — ключ правки агента (Р1): только в его ссылке, кривой не переносим; ссылка покупателя строится без него. */
/** Без косой перед `?` (T-20261111-23): сервер отвечал на `/tour/` переходом 308 на `/tour` — лишние ~0,3 с на телефоне; относительные
 *  адреса страницы чинит первый скрипт тура (`tour-page.ts:injectTour`, `history.replaceState` с косой) — как и после перехода. */
/** `tab` — вкладка страницы тура при открытии (`?vkladka=`, её читает оболочка `tools/etazhi-stranica/pokaz-obolochka.js`); без неё — «Фото». */
export const tourHref = (id: string, lang: TrialLang, k?: string | null, tab?: "plan"): string =>
  `/try/${encodeURIComponent(id)}/tour?lang=${lang}${k && /^[A-Za-z0-9_-]{22}$/.test(k) ? `&k=${k}` : ""}${tab ? `&vkladka=${tab}` : ""}`;

/** Русское число: 1 комната, 2 комнаты, 5 комнат. */
export function ruPlural(n: number, one: string, few: string, many: string): string {
  const a = Math.abs(n) % 100, b = a % 10;
  if (a > 10 && a < 20) return many;
  return b === 1 ? one : b >= 2 && b <= 4 ? few : many;
}

const en = {
  htmlLang: "en-GB",
  meta: {
    title: "RemLab for Agents",
    description: "Upload a PDF or photo and get a tour link for buyers.",
    jobTitle: "Your tour · RemLab for Agents",
  },
  shell: {
    beta: "© 2026 RemLab · Beta", privacy: "Privacy", contact: "Contact",
    langLabel: "Language", cabinet: "Partner sign in", cabinetIn: "My cabinet",
  },
  form: {
    drop: "Drop your floor plan here", kinds: "PDF or photo", choose: "choose a file", chooseOther: "choose another file",
    upload: "Build 3D", uploading: "Uploading…", mb: "MB", kb: "KB",
    areaLabel: "Total flat area, optional", areaPlaceholder: "Total flat area · optional", areaUnit: "m²", areaBad: "Enter the area as a number, e.g. 45 (or leave it empty).",
  },
  wait: {
    title: "Getting your tour ready", timerLabel: "System working time", timerCap: "system time", progressLabel: "Progress",
    loading: "Loading…", offline: "Connection lost. Trying again…", retryNow: "Retry now",
    keepTitle: "No need to wait here", keepText: "Keep this link. The tour will be on it when it's ready.", copy: "Copy link",
  },
  msg: {
    tryAgain: "Try again", upload: "Upload a floor plan",
    errorTitle: "We can't reach the server", errorText: "Please check your connection.",
    missingTitle: "We can't find this tour", missingText: "Please check the link, or upload the plan again.",
    expiredTitle: "This tour has expired", expiredText: "We keep tours for 30 days. Upload the plan again to make a new one.",
    failedTitle: "We couldn't build this tour", planFailedTitle: "We couldn't build the floor plan", cancelledText: "This upload was cancelled. Please upload the plan again.",
    noTourText: "We couldn't build a 3D tour from this plan. Please upload the plan again — a sharper image or a different plan usually helps.",
    planLink: "View the floor plan", planReadyText: "The floor plan is ready — you can open it, but we couldn't build the 3D tour.",
  },
  // адрес тура, пока тур не открывается (T-20261110-07): короткая страница вместо голого «not ready»
  tour: {
    waitTitle: "Your tour is still being prepared", waitText: "Please refresh the page in a minute.", refresh: "Refresh",
    progress: "See progress", failText: "Please upload the plan again.", status: "Upload page",
    // ссылка покупателя до «Подтвердить планировку» агента (T-20261112-40, текст владельца TG 1780)
    inactive: "This link isn’t active yet — please contact your agent",
    // Z177-n40: тура по ссылке нет — снят, срок вышел или такого не было; одна страница на все три случая (не выдаёт, было ли задание)
    goneTitle: "This link is no longer active",
    goneText: "The tour was withdrawn or its storage period has ended. If it was sent to you by mistake, please contact the person who sent it.",
    home: "Go to the home page",
  },
  done: {
    title: "Your 3D is ready", opening: "Opening the tour…", open: "View floor plan", history: "How it went", staff: "Staff mode",
    readyIn: (t: string) => `Ready in ${t}`, rooms: (n: number) => `${n} ${n === 1 ? "room" : "rooms"}`,
    scaleTitle: "Scale not verified.", scaleText: "Room sizes may be off.",
    scaleArea: "Sizes are based on the total floor area — approximate.",
  },
  sizes: {
    title: "We couldn't find the room sizes", text: "Write what you know, in any form — we'll work it out.",
    appliedTitle: "Sizes applied", appliedText: "You can refine — write more",
    label: "Room sizes", placeholder: "e.g. living room 4.8 × 3.6 m, bedroom 3 × 3 m",
    send: "Send sizes", sending: "Sending…",
    accepted: "Got it. We'll apply the sizes once the plan is built.", applying: "Applying your sizes…",
    done: "Done — the tour is updated.", failed: "We couldn't apply the sizes. Please try again.",
    partial: "Applied. Some rooms still have no sizes — they're marked on the plan.",
    noMatch: "We couldn't match these sizes to rooms on the plan. Use the room names from the plan, e.g. “Bedroom 1 3.2 × 4”.",
    sourceGone: "The original plan is no longer stored. Please upload it again.",
    busy: "The tour is still updating. Try again in a minute.", limit: "Too many updates today. Try again tomorrow.",
    forbidden: "Only the agent's link can change the tour.", error: "Couldn't send. Please try again.",
  },
  // «Спросить площади» (план try-ploshchadi-01, макет владельца TG 3980/3985): вопрос на странице ожидания и плашка на результате
  areas: {
    pill: "We're already reading your plan", unit: "m²", placeholder: "—", plan: "Your plan", cap: "Numbers match the list",
    fromPlan: "from plan", totalLabel: "Total area of the flat", totalHint: "the total alone is enough",
    roomsTitle: "Add the room areas",
    roomsLead: "We found rooms on the plan, but no areas are printed. Add the ones you know, or just the total.",
    checkTitle: "Check and add the areas",
    checkLead: (found: number, n: number) => `We found ${found} of ${n} areas on the plan — they're filled in. Correct them if they're wrong and add the rest you know.`,
    totalTitle: "Enter the total area",
    totalLead: "The plan shows no areas and no room names. The total area helps us check the sizes.",
    totalField: "Total area of the flat", totalPlaceholder: "e.g. 45",
    next: "Continue", skip: "Skip", sending: "Sending…",
    noteRooms: "All fields are optional. Your tour won't wait for your answers.",
    noteTotal: "This field is optional. Your tour won't wait for your answer.",
    badNumber: "Enter a number, for example 45 or 6.5.", outOfRange: "That number looks out of range. Check it, please.",
    verifyTitle: "Please check the numbers",
    verifySum: "The room areas add up to more than the total area.",
    verifyFar: "This number is far from what we found on the plan.",
    verifyTotal: "The total area is much larger than all the rooms together.",
    verifyConfirm: "These are right, continue",
    error: "Couldn't send. Please try again.",
    plateTitle: "Sizes not confirmed",
    plateText: "The plan shows no areas and you haven't added any. Enter the total area and we'll refine.",
    plateField: "Total area of the flat", platePlaceholder: "Total, e.g. 45", plateSend: "Refine",
  },
  // Э2 «таблица комнат» и Э3 «строим план» (план try-skvoznoy-02, С1): заголовок, столбцы и жёлтые пометки приходят с таблицей
  komnaty: {
    next: "Next", sending: "Sending…", living: "living area",
    m: "m", m2: "m²", changed: "changed", outside: "outside the flat", asksTitle: "Please check",
    building: "Building the plan", buildingNote: "Thanks — we're building the plan from your table.",
    // «Далее» нажала система — человек таблицу не видел (TG 2333): слова пунктов владельца (TG 2331), без «спасибо» и «таблицы»
    buildingAuto: "Building the floor plan", buildingNoteAuto: "Building the floor plan from your sheet.",
    waitingNote: "The room table is waiting for the uploader to press Next.",
    badNumber: "Enter a number, for example 3.2 or 14.5.", error: "Couldn't send. Please try again.",
    forbidden: "Only the uploader's link can confirm the table.", gone: "This table has already been sent.",
    // «Взято с сайта» (T-try-imya-fajla): объявление нашли по имени файла — строка под таблицей
    sajt: "Taken from the Etagi website", sajtLink: "listing",
    sajtTotal: "total", sajtLiving: "living", sajtKitchen: "kitchen",
    // несколько квартир на листе (T-pravila-98-dobavki, 98б § 5 п.2): строка-просьба и поле комментария под таблицей
    manyApts: "The plan may show several apartments — leave a comment on how to find yours",
    manyAptsLabel: "Comment", manyAptsPlaceholder: "For example: the flat on the left, outlined in red",
    // переключатель квартир (совет 106 § 3.4): на листе 2–4 целых квартиры — таблица каждой, выбранная строится
    manyAptsVybor: (n: number) => `The plan shows ${n} apartments — pick yours, or describe in the comment how to find it`,
    kvartiraN: (n: number) => `Apartment ${n}`, kvartiryLabel: "Your apartment",
    // ни одна квартира не совпала с площадью объявления (директор 29.11): по умолчанию не выбрано, без выбора «Далее» не уходит
    manyAptsNikakaya: "None of the apartments matches the listing area — pick yours",
    kvartiraNuzhna: "Pick your apartment above — without it we cannot build the plan",
    sajtHar: "listing details", sajtOpis: "description",
    // лист с номерами комнат над таблицей (T-nomera-komnat, коммит 4): номер в кружке = номер в строке таблицы
    listTitle: "Room numbers on your plan", listHint: "Numbers match the rows of the table. Tap the plan to zoom in.",
    listZoom: "Plan with room numbers, full screen", listAlt: "The plan you uploaded, with room numbers",
  },
  // Экран отказа «не план» (T-try-ne-plan; текст и кнопки — владелец TG 2253): код листа и читатель оба сказали «не план»
  notPlan: {
    title: "This doesn't look like a floor plan",
    text: "We couldn't find walls or room labels in the picture. Upload the plan from the listing, or a photo of a paper plan taken from above.",
    other: "Upload another", anyway: "Try anyway", sending: "Sending…",
    error: "Couldn't send. Please try again.", forbidden: "Only the uploader's link can continue.", gone: "This was already sent.",
  },
};

export type TrialText = typeof en;

const ru: TrialText = {
  htmlLang: "ru",
  meta: {
    title: "RemLab для агентов",
    description: "Загрузите PDF или фото плана и получите ссылку на тур для покупателей.",
    jobTitle: "Ваш тур · RemLab для агентов",
  },
  shell: {
    beta: "© 2026 RemLab · Бета", privacy: "Конфиденциальность", contact: "Контакты",
    langLabel: "Язык", cabinet: "Войти в кабинет", cabinetIn: "В кабинет",
  },
  form: {
    drop: "Перетащите план сюда", kinds: "PDF или фото", choose: "выбрать файл", chooseOther: "выбрать другой файл",
    upload: "Построить 3D", uploading: "Загружаем…", mb: "МБ", kb: "КБ",
    areaLabel: "Общая площадь квартиры, необязательно", areaPlaceholder: "Общая площадь квартиры · необязательно", areaUnit: "м²", areaBad: "Площадь — числом, например 45 (или оставьте пустым).",
  },
  wait: {
    title: "Готовим ваш тур", timerLabel: "Время работы системы", timerCap: "работа системы", progressLabel: "Ход работы",
    loading: "Загрузка…", offline: "Связь пропала. Пробуем снова…", retryNow: "Повторить сейчас",
    keepTitle: "Ждать здесь не обязательно", keepText: "Сохраните ссылку: тур появится по ней, когда будет готов.", copy: "Скопировать",
  },
  msg: {
    tryAgain: "Попробовать ещё раз", upload: "Загрузить план",
    errorTitle: "Нет связи с сервером", errorText: "Проверьте подключение к интернету.",
    missingTitle: "Тур не найден", missingText: "Проверьте ссылку или загрузите план заново.",
    expiredTitle: "Срок тура истёк", expiredText: "Мы храним туры 30 дней. Загрузите план заново, чтобы сделать новый.",
    failedTitle: "Не получилось собрать тур", planFailedTitle: "Не получилось построить планировку", cancelledText: "Эта загрузка отменена. Загрузите план заново.",
    noTourText: "По этому плану не получилось собрать 3D‑тур. Загрузите план ещё раз — обычно помогает более чёткая картинка или другой план.",
    planLink: "Посмотреть планировку", planReadyText: "Планировка готова — её можно посмотреть, но 3D‑тур собрать не получилось.",
  },
  tour: {
    waitTitle: "Тур ещё готовится", waitText: "Обновите страницу через минуту.", refresh: "Обновить",
    progress: "Ход работы", failText: "Загрузите план ещё раз.", status: "Страница загрузки",
    inactive: "Ссылка не активирована, обратитесь к вашему менеджеру",
    goneTitle: "Эта ссылка больше не действует",
    goneText: "Тур снят или срок его хранения вышел. Если вам прислали его по ошибке — свяжитесь с тем, кто прислал.",
    home: "На главную",
  },
  done: {
    title: "3D готово", opening: "Открываем тур…", open: "Посмотреть планировку", history: "Как шла работа", staff: "Служебный режим",
    readyIn: (t: string) => `Готово за ${t}`, rooms: (n: number) => `${n} ${ruPlural(n, "комната", "комнаты", "комнат")}`,
    scaleTitle: "Масштаб не подтверждён.", scaleText: "Размеры комнат могут быть неточными.",
    scaleArea: "Размеры по общей площади — примерные.",
  },
  sizes: {
    title: "Не нашли размеры комнат", text: "Напишите, что знаете, в любом виде — уточним.",
    appliedTitle: "Размеры применили", appliedText: "Можно уточнить — напишите ещё",
    label: "Размеры комнат", placeholder: "например: гостиная 4,8 на 3,6, спальня 3×3",
    send: "Отправить размеры", sending: "Отправляем…",
    accepted: "Приняли. Применим, когда план соберётся.", applying: "Применяем размеры…",
    done: "Готово — тур обновлён.", failed: "Не получилось применить размеры. Попробуйте ещё раз.",
    partial: "Применили. У части комнат размеров нет — они отмечены на плане.",
    noMatch: "Не смогли сопоставить размеры с комнатами плана. Напишите названия как на плане, например: «Спальня 1 — 3,2 на 4».",
    sourceGone: "Исходный план уже не хранится. Загрузите его заново.",
    busy: "Тур ещё обновляется. Попробуйте через минуту.", limit: "Слишком много обновлений за сутки. Попробуйте завтра.",
    forbidden: "Менять тур можно только по ссылке агента.", error: "Не удалось отправить. Попробуйте ещё раз.",
  },
  areas: {
    pill: "План уже читается", unit: "м²", placeholder: "—", plan: "Ваш план", cap: "Номера — как в списке",
    fromPlan: "с плана", totalLabel: "Общая площадь квартиры", totalHint: "достаточно и её одной",
    roomsTitle: "Впишите площади комнат",
    roomsLead: "Мы нашли комнаты на плане, но площадей на нём нет. Впишите, какие знаете, или хотя бы общую.",
    checkTitle: "Проверьте и допишите площади",
    checkLead: (found: number, n: number) => `На плане нашли ${found} ${ruPlural(found, "площадь", "площади", "площадей")} из ${n} — они уже подставлены. Поправьте, если не так, и впишите остальные, какие знаете.`,
    totalTitle: "Укажите общую площадь",
    totalLead: "На плане нет ни площадей, ни названий комнат. Общая площадь квартиры поможет проверить размеры.",
    totalField: "Общая площадь квартиры", totalPlaceholder: "например, 45",
    next: "Продолжить", skip: "Пропустить", sending: "Отправляем…",
    noteRooms: "Все поля необязательные. Результат не ждёт ваших ответов.",
    noteTotal: "Поле необязательное. Результат не ждёт вашего ответа.",
    badNumber: "Впишите число, например 45 или 6,5.", outOfRange: "Такое число не похоже на площадь. Проверьте, пожалуйста.",
    verifyTitle: "Проверьте цифры",
    verifySum: "Площади комнат вместе больше общей площади.",
    verifyFar: "Это число сильно отличается от найденного на плане.",
    verifyTotal: "Общая площадь намного больше всех комнат вместе.",
    verifyConfirm: "Всё верно, продолжить",
    error: "Не удалось отправить. Попробуйте ещё раз.",
    plateTitle: "Размеры не подтверждены",
    plateText: "На плане нет площадей, и вы их не указали. Впишите общую площадь — уточним.",
    plateField: "Общая площадь квартиры", platePlaceholder: "Общая, например 45", plateSend: "Уточнить",
  },
  komnaty: {
    next: "Далее", sending: "Отправляем…", living: "жилая",
    m: "м", m2: "м²", changed: "изменено", outside: "вне квартиры", asksTitle: "Проверьте",
    building: "Строим план", buildingNote: "Спасибо — строим план по вашей таблице.",
    buildingAuto: "Строим планировку", buildingNoteAuto: "Строим планировку по вашему листу.",
    waitingNote: "Таблица комнат ждёт «Далее» от того, кто загрузил план.",
    badNumber: "Впишите число, например 3,2 или 14,5.", error: "Не удалось отправить. Попробуйте ещё раз.",
    forbidden: "Подтвердить таблицу можно только по ссылке загрузившего.", gone: "Таблица уже отправлена.",
    sajt: "Взято с сайта Этажей", sajtLink: "объявление",
    sajtTotal: "общая", sajtLiving: "жилая", sajtKitchen: "кухня",
    manyApts: "Возможно, на планировке несколько квартир — оставьте комментарий, как найти вашу",
    manyAptsLabel: "Комментарий", manyAptsPlaceholder: "Например: квартира слева, обведена красным",
    manyAptsVybor: (n: number) => `На планировке ${n} ${ruPlural(n, "квартира", "квартиры", "квартир")} — выберите вашу или опишите в комментарии, как её найти`,
    kvartiraN: (n: number) => `Квартира ${n}`, kvartiryLabel: "Ваша квартира",
    manyAptsNikakaya: "Ни одна квартира не совпала с площадью объявления — выберите вашу",
    kvartiraNuzhna: "Выберите вашу квартиру выше — без этого план не построить",
    sajtHar: "характеристики", sajtOpis: "описание",
    listTitle: "Номера комнат на плане", listHint: "Номера — как в строках таблицы. Нажмите на план, чтобы увеличить.",
    listZoom: "План с номерами комнат на весь экран", listAlt: "Ваш план с номерами комнат",
  },
  notPlan: {
    title: "Не похоже на план квартиры",
    text: "Мы не нашли на картинке стен и подписей комнат. Загрузите план из объявления или фото бумажного плана сверху.",
    other: "Загрузить другой", anyway: "Всё равно попробовать", sending: "Отправляем…",
    error: "Не удалось отправить. Попробуйте ещё раз.", forbidden: "Продолжить можно только по ссылке загрузившего.", gone: "Уже отправлено.",
  },
};

export const TEXT: Record<TrialLang, TrialText> = { en, ru };
export const textOf = (lang: TrialLang): TrialText => TEXT[lang];
