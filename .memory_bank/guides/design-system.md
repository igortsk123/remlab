---
tier: 2
topic: design-system
scope: Дизайн экранов remlab — задача → готовый компонент → эталонный экран → снимок; для новых экранов (ЛК, админка)
updated: 2026-12-23
last_verified: 2026-12-23
importance: high
source: manual
---

# Дизайн экранов remlab — справочник «что брать»

Здесь описано то, что уже есть в коде, — новый стиль не вводим. Правила токенов и грабли — в `.claude/rules/ui-rules.md`,
этот файл их не повторяет. Образец — справочник sup2 (`.memory_bank/guides/design-system.md` там), разбор
T-20261223-sup2-analiz. Цель: агент собирает экран из готовых частей, а не придумывает его вид.

## Главное
- Дизайн-система — **Untitled UI React** (копии в `components/base/**`, `components/application/**`). Недостающий
  компонент копируем из github.com/untitleduico/react (main) в тот же путь, правим минимально (строгий TS, линт).
  Figma-книга Untitled UI от владельца — `QERVV4a2Fpa1FmsZ5LGW3S`; витрина — untitledui.com/components.
- Токены — только семантические UUI (`bg-primary`, `text-tertiary`, `border-secondary`…); бренд (терракота) — только
  `styles/brand.css`. Иконки — `@untitledui/icons`.
- На экране — только нужное для дела: без лишних подписей и пояснений; пояснение — под `HintPopover`. В надписях —
  «система», не «нейросеть»; простыми словами.
- Новый вид страницы — сперва макет и согласие владельца, потом логика. Страница 3D — `/demo` как есть плюс только
  просимое (ADR-0550).

## Каркас страницы
- Обёртка — классы `app/globals.css` на токенах UUI: `.container` (ширина `--maxw`, поля), `.stack` (колонка, зазор 16),
  `.row` (строка с переносом), `.card`, `.note`, `.muted`, `.eyebrow`. Свои копии не заводить.
- Один `<h1>` на страницу (`app/start/page.tsx:29`, `app/calc/remont/page.tsx:47`), под ним при нужде — строка `.muted`.
- Тап-зоны ≥ 44 px; mobile-first, проверка 375×667 и ПК.

## Что брать
| Задача | Компонент | Где уже так сделано |
|---|---|---|
| Главное действие, ссылка-кнопка | `Button` (`components/base/buttons/button.tsx`; `color` primary/secondary/tertiary/link-gray, `size`, `href`) | `app/calc/page.tsx`, `components/manager/ManagerPage.tsx` |
| Кнопка-пилюля «+ добавить…» | `Button size="sm" className="rounded-full"` | `.claude/rules/ui-rules.md` |
| Поле ввода | `Input` (`components/base/input/input.tsx`; `onChange` отдаёт строку) | `components/calc/LeadModal.tsx:102` |
| Число с запятой («1,2») | `NumInput` (`components/calc/NumInput.tsx`) | `components/calc/MaterialParams.tsx` |
| Многострочный текст | `TextArea` (`components/base/textarea/`) | `components/ReportProblem.tsx` |
| Выбор из списка | `select-native` (`components/base/select/select-native.tsx`) — нативный, лучше на телефоне | `components/calc/MaterialParams.tsx` |
| Да/нет, согласие | `Checkbox` (`components/base/checkbox/`) | `components/calc/LeadModal.tsx` |
| Выбор из нескольких плашками | наш `Chip` (`components/base/chip/`) | `components/SelectChips.tsx`, `components/SelectRoom.tsx` |
| Статус, метка | `Badge` (`components/base/badges/badges.tsx`) | `app/lab/page.tsx`, `app/p/[id]/preview/page.tsx` |
| Пояснение «i» | только наш `HintPopover` (`components/base/hint/hint-popover.tsx`; тап, RAC Tooltip на телефоне не работает) | `components/calc/SurfaceEditor.tsx` |
| Окно поверх страницы | `ModalOverlay isOpen isDismissable` + `Modal` + `Dialog` (`components/application/modals/modal.tsx`) | `components/calc/LeadModal.tsx:69-71` |
| Загрузка | `LoadingIndicator` (`components/application/loading-indicator/`) | `components/manager/ManagerPage.tsx` |
| Шаги, прогресс | `ProgressBarBase` (`components/base/progress-indicators/progress-indicators.tsx`) | `components/Progress.tsx`, `components/StyleQuiz.tsx` |
| Вкладки | `Tabs` (`components/application/tabs/`) — есть, на экранах ещё нет | — |
| Форма без JS (server action) | нативные `<input>/<select>` с классами в стиле InputBase, `name` обязателен | `app/e/[id]/page.tsx:14` (`inputCls`), `:95` |
| **Таблица, список строк (ЛК, админка)** | **Untitled UI `Table` / `TableCard`** — в коде ещё нет, см. ниже | — |

## Таблицы — Untitled UI (прислал владелец 23.12)
- Источник: untitledui.com/components/tables и Figma `QERVV4a2Fpa1FmsZ5LGW3S`; код —
  файл components/application/table/table.tsx из github.com/untitleduico/react (у нас его пока нет) (экспорт `Table`, `TableCard`;
  части `Table.Header`, `Table.Head`, `Table.Row`, `Table.Cell`, `TableCard.Header`, `TableRowActionsDropdown`).
- Перед первым экраном с таблицей скопировать вместе с зависимостями: components/base/dropdown/ оттуда же (в remlab нет);
  `badges`, `checkbox`, `tooltip`, `utils/cx.ts` уже есть. Пагинация — components/application/pagination/ оттуда же.
- Вид: `TableCard.Root` → `TableCard.Header` (заголовок, число строк бейджем, действия справа) → `Table` `size="sm"` для
  плотных списков админки, `md` — для ЛК покупателя. Числа — по правому краю, `tabular-nums`; пустая ячейка — пусто.
- На телефоне широкая таблица прокручивается внутри карточки (`overflow-x-auto`), страница вбок не едет; для ЛК
  покупателя с 1–3 колонками — список карточек вместо таблицы.
- Старые таблицы на `<table>` с inline-стилями (`components/partner/FunnelTable.tsx`, `components/trial/KomnatyTable.tsx`)
  образцом для новых экранов не брать.

## Состояния экрана
Каждый экран: загрузка → `LoadingIndicator`; ошибка → `.note` + `Button` «Повторить»; нет доступа — `.note` с тем, что
делать; пусто — строка `.muted` «что нажать, чтобы появилось». Образец всех четырёх — `components/manager/ManagerPage.tsx:47-50, 66-68`.

## Эталонные экраны
| Экран | Код | Чем образец |
|---|---|---|
| Страница менеджера (список + действия) | `app/manager/page.tsx` → `components/manager/ManagerPage.tsx`, `SendRow.tsx` | состояния, кнопки, строка списка — основа для ЛК |
| Отчёт партнёра (цифры) | `app/partner/report/page.tsx` → `components/partner/ReportPage.tsx` | числа, доли, вид на телефоне (таблицу заменит UUI) |
| Калькулятор (форма) | `app/calc/remont/page.tsx`, `components/calc/*` | поля, `NumInput`, подсказки, чипы |
| Окно заявки | `components/calc/LeadModal.tsx` | модалка, поле, согласие |
| Серверная форма | `app/e/[id]/page.tsx` | форма без JS |
| Внутренняя страница | `app/lab/page.tsx` | бейджи, блоки-карточки |

Снимки эталонов — позже (шаг 5 разбора sup2: `toHaveScreenshot` в e2e, 375 и ПК); до них сверять глазом по живой странице.

## Что не образец
- `/try` — свой вид по кадру владельца (`styles/try-dizajn.css`, CSS-модули `components/trial/*.module.css`): правки
  /try — в нём, в новые экраны не переносить.
- `/demo` — статическая страница вне Next.js (`tools/scout/flat215-demo/index.html`, `core/demo-planner.md`).
- Страницы, которые собирает Python строками HTML (`tools/scout/konveyer/stranica*.py` и др.): новые экраны для людей —
  на Next.js по этому справочнику.

## Проверка экрана перед сдачей
1. Решает задачу из брифа; одно главное действие видно сразу.
2. Что тут лишнее: подписи, повторы, вторые строки, оговорки о данных — убрать.
3. Те же компоненты, что в таблице «Что брать»; своих цветов и копий примитивов нет.
4. Числа справа; один цвет — один смысл; бренд только из `styles/brand.css`.
5. 375×667: тап ≥ 44 px, длинные названия не ломают раскладку, нет прокрутки страницы вбок; ПК.
6. Все состояния: загрузка, ошибка, пусто, много строк, успех.
7. RU/EN, если экран двуязычный; `pnpm -s typecheck` и `pnpm lint` чисты.
