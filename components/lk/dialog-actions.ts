// Ряд кнопок внизу окна: на телефоне — друг под другом на всю ширину, на ПК — справа, ВСЕ кнопки ряда одной ширины (по самой длинной подписи).
// Правило владельца 29.12 (n47 ч.4, n54): «Отмена» и основная кнопка рядом — не 90 и 143 px. Новое окно с рядом кнопок — этот класс, а не `sm:flex-row sm:justify-end`;
// охраняет `tests/unit/z177-n54-knopki-okon.test.ts`.
export const DLG_ACTIONS = "flex flex-col-reverse gap-3 sm:ml-auto sm:grid sm:w-fit sm:auto-cols-fr sm:grid-flow-col";

/** Ряд из трёх и более кнопок с длинными подписями («Скачать XML (ФНС 5.03)» · «Скачать PDF» · «Закрыть»): в окне 560 px рядом не встанут — друг под другом, каждая на всю ширину (одной ширины). */
export const DLG_ACTIONS_STACK = "flex flex-col-reverse gap-3 sm:flex-col";
