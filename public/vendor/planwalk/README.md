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
| `planwalk.html` (наш, с правками; = `dist/planwalk.html` + правки 1–4, «чистый вид» А1–А9 и «площадь без округления» ниже) | `dd5c81b8fe56289978025a0a12dc5098c4b2d39a39b63da113ff902913802d08` |
| `LICENSE` | `47bcf4133e8dbf73b780c8477d60522b557623f6962f3e05d10e38bbde62e566` |
| `THIRD_PARTY_LICENSES.md` | `1edd9be3ba3762e7885e306774b40236d092c0ba5f053a084c35cf82d9b99b6f` |

## Наши правки в `planwalk.html` (переносить при обновлении сборки)
Параметр адреса `?issues=0` — просмотрщик не показывает панель проверок «Issues: …» и значок «⚠ N» (ADR-0299: служебное не для покупателя).
Без параметра — всё как в сборке. Замечания просмотрщик считает как раньше, прячется только показ. 4 места (минифицированный файл, строки 4551 и 4594):
1. 4551, сигнатура верхней полосы `$g({…,onLayout:u})` → `$g({…,onLayout:u,hideIssues=!1})`;
2. 4551, `let ue=()=>E>0&&S&&T!=="walk";` → `let ue=()=>E>0&&S&&T!=="walk"&&!hideIssues;`;
3. 4551, `o.hidden=!ue(),C.hidden=E===0,` → `o.hidden=!ue(),C.hidden=E===0||hideIssues,`;
4. 4594, вызов `$g({…,onLayout:()=>{Xe(),Oe(),Dt()}})` → `$g({…,onLayout:()=>{Xe(),Oe(),Dt()},hideIssues:new URLSearchParams(location.search).get("issues")==="0"})`.

### «Чистый вид» для покупателя (T-try-brodilka-chistyj-vid, 29.11) — тот же `?issues=0`, второго параметра нет
При `issues=0` служебные кнопки просто НЕ создаются в верхней полосе (значит их нет и в «Menu» на телефоне — меню собирается из детей полосы). Остаётся управление видом.
А1. 4594, начало создания окна `B1`: `let r=Object.fromEntries(qc.map(…` → `let hideTools=new URLSearchParams(location.search).get("issues")==="0",r=Object.fromEntries(qc.map(…`.
А2–А3. 4594, полоса `b=Ge("div",{class:"pw-bar"},…)`: элементы от списка примеров до кнопки Help обёрнуты `...(hideTools?[]:[ d, Paste JSON, Export GLB, Export PNG, Standalone HTML, p.controls (Copy link / Copy long link / Share image), v.toolbarButton (Report a bad reading), f.button (About), Help ])`.
А4. «Scale estimated»: `Ag(n,e)` → `Ag(n,e,clean)` (4421); вызов `f=Ag(Ge,…,hideTools?{ru:<lang=ru?"Масштаб приблизительный":"">,ruTip:<lang=ru?"В заметке к плану масштаб указан приблизительно.":"">}:null)` (4594); текст значка `clean&&clean.ru||Bt("scaleBadge")`, подсказка `clean&&clean.ruTip||Bt("scaleBadgeTip")`; нажатие значка `{clean||u()}` — About покупателю не открывается. Язык значка — из `?lang=` адреса (`ru` — русский; просмотрщик сам знает только en/pl); `lang=ru|en` кнопка тура передаёт (`trWalkHref`).
А5. 4594, вызов `$g({…,openFile:()=>N.click(),…})` → `openFile:hideTools?void 0:()=>N.click()` («Open file» в меню телефона).
А6. 4594, `k.registerMenuHead(Wc({…}).el)` → `hideTools||k.registerMenuHead(…)` (переключатель PL/EN в шапке меню).
Проверка — тот же тест `tests/unit/trial-brodilka-bez-paneli.test.ts` (блок «чистый вид»). Не переведено (отдельная задача): Dollhouse/Orbit/Top/Walk, Explode, Cutaway, Labels, Textures, слово «Menu».

### Площадь без округления (T-20261207-14, 07.12; владелец TG 4196)
П1. 4409, функция площади `Zo`: `new Intl.NumberFormat(t,{maximumFractionDigits:1})` → `maximumFractionDigits:2` — площадь как на листе (5,93 = 5,93), действует на всех, без параметра адреса. То же число пишет 2D (`areaText`, `lib/trial/plan-edit.ts`).
Проверка — `tests/unit/trial-plan-edit.test.ts` («площадь: 3D (Planwalk) пишет то же число»): вырезает `Zo` из файла; при переименовании упадёт.

Имена `ue`/`C`/`o`/`S`/`E` в новой сборке будут другими — искать по смыслу (показ панели, значок «⚠», число замечаний). Проверка — `tests/unit/trial-brodilka-bez-paneli.test.ts`
(вырезает эти правила из файла и считает их; при переименовании упадёт — тогда перенести правки заново, а не ослаблять тест).

Как подключён: страница сама по себе (одним файлом, внешних загрузок нет). План — plan.v1 задания — берёт по адресу
`?plan=<полный адрес /api/trial/<id>/plan?o=…>` (только ключ владельца; без него 404). Язык просмотрщика — en/pl (`?lang=`),
русского у него нет. Потолок плана — 2 млн знаков (`MAX_PLAN_CHARS` просмотрщика = `TRIAL_PLAN_MAX` в `contracts/trial.ts`).
Кнопка тура добавляет `&lang=ru|en&issues=0`; страница владельца `/check?o=` и прямой `planwalk.html` — без него (проверки видны).

**Обновлять** — новой сборкой planwalk целиком (три файла разом), с новыми sha256 в этой таблице и с переносом наших правок (раздел выше);
проверить кнопку на задании с планом (e2e `e2e/trial-etazhi.spec.ts`, кадр «3D») и кнопку тура «Пройтись в 3D» (панели/значка нет).
