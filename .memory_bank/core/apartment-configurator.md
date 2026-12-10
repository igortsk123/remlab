---
tier: 1
topic: apartment-configurator
scope: 3D-конфигуратор квартиры — устройство
tier2: "../domain/flat3d-configurator.md"
updated: 2026-12-10
importance: high
source: manual
status: working
source_of_truth: canonical
last_verified: 2026-12-10
review_after: 2026-12-28
---

# 3D-конфигуратор квартиры — Tier 1

**05.11:** основной сценарий — `/demo` со шторкой; `/flat` не в ходу, его мост строит 3D `/demo` — [[flat3d-configurator]].

**Что это:** `/flat` — покупатель ходит по квартире в 3D и собирает её:
пол, кухня с техникой, плитка санузла, стены, мебель. Видит сумму и строку сертификата, сохраняет подбор ссылкой. Вход — `?coll=`, `?s=`, `?c=`. Квартира — из реестра застройщиков
[[partners]] через одну точку `lib/configurator/source.ts` (ADR-0258).

**Работа (ADR-0221/0224):** 3D на весь экран, выбор — полосой внизу (`BuildBar.tsx`).

**Режимы:** бродилка · сверху (`viewer.ts:setViewMode`, `setTopStyle`; квартира — `lib/viewer3d/flat-scene.ts`) · фото (`setPhotoPose`, `LivePhoto.tsx`) · план (`PlanView.tsx`); телефон — «Фото».

**Мебель /flat:** сдвиг, поворот 15°, стулья группой (ADR-0227, 0230).
**Из чего собрано** (Tier 2): ядро — `contracts/apartment.ts`, `lib/configurator/resolve.ts`; сцена — `lib/viewer3d/*`;
сохранение — `flat_configs`; вход с витрины — `lib/configurator/fromDemo.ts` (`?demo=&flat=`).

**Общий движок с демо (ADR-0288):** `lib/viewer3d` собирается и бандлом для `/demo` (`demo-scene.ts`); предмет = опора
+ модель (сдвиг без пересоздания), фото-поза = серверная камера (`viewer.ts:photoRay`).

**С 14–15.10 (ADR-0281):** отмена (`lib/configurator/history.ts`), ковёр/ваза, ленты — Tier 2.
**С 16.10 (demo-06/07, ADR-0297/0298):** пол и стены витрины — опции места из группы застройщика (`source.floorChoiceOf`,
`source.finishChoiceOf(hit,"wall")`, `?opt=`), итоги `totals.bySettlement`/`byBudget` (ADR-0308); UK-двойник — курс × маска (ADR-0328, `demo-mask.ts`) — Tier 2.
**С 11–12.11:** свет F + шторы (ADR-0367), пол CC0 (ADR-0365, `data/flat3d/floor-scans.json`), картины (ADR-0366,
`lib/configurator/wall-art.ts`); прогулка `lib/viewer3d/walk-motion.ts` (телефон — `walk-aim.ts`, ADR-0387); «Переместить» — поворот 90° в /demo, 15° в /flat (ADR-0378);
двери и ковёр — `lib/viewer3d/opening-ir.ts` (сторона и петля двери в 3D /demo и туров этажей = как на 2D-плане: одно правило `tools/scout/flat215-demo/index.html:trOpeningsOf` → `trDveriKomnat`, только для показа; выключатель `tools/scout/rules/tur-ekran.json:dveri_kak_na_plane`, 10.12, 9b7661cbf), `lib/viewer3d/kits/bedroom.ts:buildRug` — Tier 2 § «Движок сцены 3D».
**Косые комнаты** (30.11) — `lib/viewer3d/rooms.ts:buildPolyRoom`. **Нет:** маски перекраски, лайтмапов. Кухня (`lib/viewer3d/kits/kitchen.ts`) на паузе (08.11).

**Уроки:** `lessons/flat3d-configurator.md` · [[demo-planner]]
