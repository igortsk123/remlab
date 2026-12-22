# planwalk — откуда он и когда обновлять

Просмотрщик плоского плана в 3D (вид сверху «домиком» и прогулка внутри) для кнопки «Посмотреть в 3D»
на странице итога владельца `/try/<id>/check?o=…` (Э4 плана `try-skvoznoy-02`, срез С1; владелец TG 2034)
и для кнопки «Пройтись в 3D» в туре /try (`tools/scout/flat215-demo/index.html`, `trWalkHref`).

Файлы скопированы из сборки planwalk v0.3.2, коммит `fa1a280a2c017a3a4c04ee47d8763ac493a594ef`
(31.10.2026), MIT © Paweł Czerwiński; внутри — three.js 0.186.1 (MIT), лицензии — `LICENSE` и `THIRD_PARTY_LICENSES.md` рядом.
**`LICENSE` и `THIRD_PARTY_LICENSES.md` — без изменений. `planwalk.html` правлен нами (T-try-brodilka-issues-0, 29.11)** — см. «Наши правки» ниже;
sha256 исходной сборки (до правки) — `955ebb3dc66da7cfd0ce8f04ee61f0b02e5b643c36605de1e50740c7ef346555`.

| Файл | sha256 |
| --- | --- |
| `planwalk.html` (наш, с правками; = сборка с патчем стыков + правки 1–4, «чистый вид» А1–А9, «площадь без округления», «коробки мебели» и «взгляд пальцем» ниже) | `2eb0ddc92693029bc5895b50c9b55dee74e94f4011e8f3c7dc72f55e915a3b05` |
| `LICENSE` | `47bcf4133e8dbf73b780c8477d60522b557623f6962f3e05d10e38bbde62e566` |
| `THIRD_PARTY_LICENSES.md` | `1edd9be3ba3762e7885e306774b40236d092c0ba5f053a084c35cf82d9b99b6f` |

## Наш патч исходников: стыки стен без «звёздочек» (T-20261207-30б, 07.12; владелец TG 4405)
Сборка строила каждую стену коробкой и удлиняла касающиеся концы на половину толщины — на косых изломах (эркер) углы торчали зубцами.
Теперь в узле соседние грани режутся по общей точке (скос), как в 2D (`lib/trial/wall-shapes.ts`): куски стены у узла — призмы, прочие — коробки.
Столкновения при прогулке не менялись (`wall.ext`), меняется только рисунок.
Проём доходит до самого угла (ближе, чем срез: остеклённый балкон) — этот стык не режется, остаётся коробками, как в сборке.

Патч — `tools/floorplan/planwalk/styki.patch` (`viewer/src/joints.js` новый, `geometry.js`, `scene.js`; тесты `tests/viewer/joints.test.mjs`
новый и `scene.test.mjs`: в проверке разреза стен призмы считаются вместе с коробками).
Пересборка: чистые исходники planwalk на коммите `fa1a280` → `npm ci` → `npm run build` (без патча sha256 = исходной сборки выше) →
`git apply <repo>/tools/floorplan/planwalk/styki.patch` → `npm run build` → `dist/planwalk.html`, sha256 `6ec2574bf3049672ac162f94b18c8515d863095dd422b94a25ea941a8e513c19` →
перенести правки из раздела ниже. Пересборка переименовывает короткие имена: тесты репозитория, которые вырезают куски по именам
(`trial-brodilka-bez-paneli`, `trial-plan-edit`, `test_proyomy_v_stene`), обновить вместе с ней, проверки не ослаблять.

## Наши правки в `planwalk.html` (переносить при обновлении сборки)
Параметр адреса `?issues=0` — просмотрщик не показывает панель проверок «Issues: …» и значок «⚠ N» (ADR-0299: служебное не для покупателя).
Без параметра — всё как в сборке. Замечания просмотрщик считает как раньше, прячется только показ. 4 места (минифицированный файл, строки 4551 и 4594):
1. 4551, сигнатура верхней полосы `Kg({…,onLayout:u})` → `Kg({…,onLayout:u,hideIssues=!1})`;
2. 4551, `let ue=()=>E>0&&S&&T!=="walk";` → `let ue=()=>E>0&&S&&T!=="walk"&&!hideIssues;`;
3. 4551, `o.hidden=!ue(),R.hidden=E===0,` → `o.hidden=!ue(),R.hidden=E===0||hideIssues,`;
4. 4594, вызов `Kg({…,onLayout:()=>{Xe(),Oe(),Ut()}})` → `Kg({…,onLayout:()=>{Xe(),Oe(),Ut()},hideIssues:new URLSearchParams(location.search).get("issues")==="0"})`.

### «Чистый вид» для покупателя (T-try-brodilka-chistyj-vid, 29.11) — тот же `?issues=0`, второго параметра нет
При `issues=0` служебные кнопки просто НЕ создаются в верхней полосе (значит их нет и в «Menu» на телефоне — меню собирается из детей полосы). Остаётся управление видом.
А1. 4594, начало создания окна `B1`: `let r=Object.fromEntries(Jc.map(…` → `let hideTools=new URLSearchParams(location.search).get("issues")==="0",r=Object.fromEntries(Jc.map(…`.
А2–А3. 4594, полоса `b=Ge("div",{class:"pw-bar"},…)`: элементы от списка примеров до кнопки Help обёрнуты `...(hideTools?[]:[ d, Paste JSON, Export GLB, Export PNG, Standalone HTML, p.controls (Copy link / Copy long link / Share image), v.toolbarButton (Report a bad reading), f.button (About), Help ])`.
А4. «Scale estimated»: `Dg(n,e)` → `Dg(n,e,clean)` (4421); вызов `f=Dg(Ge,…,hideTools?{ru:<lang=ru?"Масштаб приблизительный":"">,ruTip:<lang=ru?"В заметке к плану масштаб указан приблизительно.":"">}:null)` (4594); текст значка `clean&&clean.ru||Bt("scaleBadge")`, подсказка `clean&&clean.ruTip||Bt("scaleBadgeTip")`; нажатие значка `{clean||u()}` — About покупателю не открывается. Язык значка — из `?lang=` адреса (`ru` — русский; просмотрщик сам знает только en/pl); `lang=ru|en` кнопка тура передаёт (`trWalkHref`).
А5. 4594, вызов `Kg({…,openFile:()=>N.click(),…})` → `openFile:hideTools?void 0:()=>N.click()` («Open file» в меню телефона).
А6. 4594, `k.registerMenuHead(Yc({…}).el)` → `hideTools||k.registerMenuHead(…)` (переключатель PL/EN в шапке меню).
Проверка — тот же тест `tests/unit/trial-brodilka-bez-paneli.test.ts` (блок «чистый вид»). Не переведено (отдельная задача): Dollhouse/Orbit/Top/Walk, Explode, Cutaway, Labels, Textures, слово «Menu».

### Площадь без округления (T-20261207-14, 07.12; владелец TG 4196)
П1. 4409, функция площади `Ko`: `new Intl.NumberFormat(t,{maximumFractionDigits:1})` → `maximumFractionDigits:2` — площадь как на листе (5,93 = 5,93), действует на всех, без параметра адреса. То же число пишет 2D (`areaText`, `lib/trial/plan-edit.ts`).
Проверка — `tests/unit/trial-plan-edit.test.ts` («площадь: 3D (Planwalk) пишет то же число»): вырезает `Ko` из файла; при переименовании упадёт.

### Коробки мебели /try (T-20261208-29, 08.12; владелец TG 4698)
Вещь плана с признаком `x-tovar` (кладёт `tools/floorplan/korobki.py` при включённом `try-korobki.json`) — один параллелепипед: тёплый (`true`, товар такой
роли в каталоге есть) или серый (`false`). Без признака — всё как в сборке. 5 мест:
М0. проверка схемы удаляет все ключи `x-…`: `if(mM(P.key)){p(P);continue}` — `x-tovar` не удаляется;
М1. разбор плана, список `furniture`: к полям добавлено `goods:x["x-tovar"]`;
М1а. сборка модели этажа (`a.furniture.map`): к полям вещи добавлено `goods:p.goods`;
М2. построитель мебели `cg`: `(On(Oc,x)?Oc[x]:Oc.box)(…)` → при `typeof n.goods=="boolean"` — коробка материала `f:goods` / `f:nogoods`;
М3. таблица цветов: `"f:goods":"#d59a78","f:nogoods":"#b0b0ad"`.
Проверка — `tests/unit/trial-korobki.test.ts` (ищет эти места в файле).

### Взгляд пальцем: вертикаль «тащит картинку» (22.12; владелец TG 4449/4450)
В прогулке касанием правая половина экрана ведёт взгляд: `W.pitch=wn(W.pitch-(I.clientY-Q.y)*.005,…)` — свайп вниз уводил взгляд вниз (штурвал).
Теперь `…*.005*LOOK_TOUCH_Y_SIGN`, где `let LOOK_TOUCH_Y_SIGN=-1,LOOK_TOUCH_X_SIGN=-1,Re=new Map;` стоит перед обработчиком `pointermove` сцены (2 места, мышь с блокировкой указателя — `mousemove`
рядом — не тронута). Число `-1` — то же, что `TOUCH_LOOK_Y_SIGN` в `lib/viewer3d/look-input.ts` (одна настройка на все туры); сверяет `tests/unit/look-kasanie-znak.test.ts`.
ГОРИЗОНТАЛЬ (22.12, ❓26 «да»): раньше `W.yaw+=(I.clientX-Q.x)*.005` поворачивал взгляд ПО пальцу (вправо — вправо), картинка убегала. Теперь `…*.005*LOOK_TOUCH_X_SIGN`, `LOOK_TOUCH_X_SIGN=-1` рядом с `LOOK_TOUCH_Y_SIGN` (всего 2 места); число — то же, что `PLANWALK_TOUCH_X_SIGN` в `look-input.ts`. Мышь (`W.yaw+=I.movementX*.0022`) не тронута; левая половина — джойстик — тоже.

Имена `ue`/`R`/`o`/`S`/`E` в новой сборке будут другими — искать по смыслу (показ панели, значок «⚠», число замечаний). Проверка — `tests/unit/trial-brodilka-bez-paneli.test.ts`
(вырезает эти правила из файла и считает их; при переименовании упадёт — тогда перенести правки заново, а не ослаблять тест).

Как подключён: страница сама по себе (одним файлом, внешних загрузок нет). План — plan.v1 задания — берёт по адресу
`?plan=<полный адрес /api/trial/<id>/plan?o=…>` (только ключ владельца; без него 404). Язык просмотрщика — en/pl (`?lang=`),
русского у него нет. Потолок плана — 2 млн знаков (`MAX_PLAN_CHARS` просмотрщика = `TRIAL_PLAN_MAX` в `contracts/trial.ts`).
Кнопка тура добавляет `&lang=ru|en&issues=0`; страница владельца `/check?o=` и прямой `planwalk.html` — без него (проверки видны).

**Обновлять** — новой сборкой planwalk целиком (три файла разом), с новыми sha256 в этой таблице и с переносом наших правок (раздел выше);
проверить кнопку на задании с планом (e2e `e2e/trial-etazhi.spec.ts`, кадр «3D») и кнопку тура «Пройтись в 3D» (панели/значка нет).
