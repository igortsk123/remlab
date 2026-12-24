---
tier: 2
topic: try-isklyucheniya-spisok
scope: "/try: всё, что код меняет поверх ответа нейросети (2D, 3D, мебель)"
updated: 2026-12-24
importance: high
source: T-20261220-isklyucheniya (Z97), владелец TG 3704; код eb555fc72
status: working
tier1: ../core/try-isklyucheniya.md
---

# /try: где код поступает не так, как ответила нейросеть

Основное правило (TG 7391/7395/7493, ADR-0569): показываем ответ нейросети; код лишь подгоняет проёмы к стандарту, делает фасад
одной толщины и ставит декор. Всё остальное — в таблицах ниже. **Это единственный список** (владелец TG 3704): появилось новое
исключение — сначала строка здесь, иначе тест `tests/floorplan/test_try_isklyucheniya.py` красный.

В колонке «чьё слово»: номер сообщения владельца или **самовольное** — слова владельца не нашли, кандидат на откат (не откатываем
без отдельного слова); «оставлено / откат: советник за владельца 20.12 (TG 3709), ADR-0569 (п.N)» — одно из девяти самовольных, по нему решил советник (итог — в конце файла). Запись «файл правил : ключ = вкл/выкл» — выключатель и его состояние сейчас (тест сверяет с файлом).

## Мебель

| Что видит человек | Что делает код вместо ответа нейросети | Чьё слово | Где в коде | Выключатель |
|---|---|---|---|---|
| на балконе и лоджии нет мебели — ни на плане 2D, ни в 3D | не берёт предметы нейросети, стоящие на балконе/лоджии (комната предмета — где его центр); сам балкон остаётся в 3D (коробка комнаты есть и пустой); прежние туры при перевыпуске и доработке мебель теряют | владелец TG 3704 («пока») | `tools/floorplan/korobki.py:bez_ulicy` (доработка рамкой — `tools/floorplan/dorabotka_storozh.py:bez_ulichnyh`; комнаты — `korobki.komnaty_itoga`, признак — `tools/floorplan/etazhi/plan_to_result.py:ulichnaya`); на странице 2D — `tools/scout/flat215-demo/index.html:naUlice` | `try-korobki.json:bez_mebeli_na_ulice=вкл` |
| В удалённой комнате мебели нет | не рисует её предметы | TG 7357 | `tools/scout/flat215-demo/index.html:trPlanLayout` | нет |
| Вместо предмета — наш товар | подбирает товар по типу и размеру; крупнее места — уменьшает целиком; нет модели — брусок «пока без модели»; модели тяжелее 5 МБ и без живого фото не берёт | TG 4267, TG 8026; уменьшение — владелец 14.12 | `tools/scout/opus_mebel_tur.py:vybrat`, `tools/scout/opus_mebel_tur.py:vpisat` | `opus-mebel-tur.json:bez_povtorov=выкл`, `opus-mebel-tur.json:novye_pervymi=вкл` (новые модели первыми, TG 7664) |
| Ковры и зеркала плоские | кладёт плиту каталожного размера, а не 3D-модель | TG 4341/4348 | `tools/scout/opus_mebel_tur.py:sdelat` | нет |
| Мебель не загораживает двери | сдвигает предмет вдоль своей стены | TG 4417/4422/4436, TG 7423 | `tools/scout/opus_dveri.py:prover` | `opus-mebel-tur.json:dveri_ne_zagorazhivat=вкл` |
| Мебель не через стену и не на другом предмете | предмет, вылезший за свою комнату или севший на другой предмет (и в другой комнате), сдвигает на наименьшее смещение (до 60 см, без поворота и смены размера; зона двери не хуже); места нет — остаётся, строка в журнале сборки и счётчик `stats.mesto` | TG 3990/3998, TG 4081 (❓52 «да») | `tools/scout/opus_storozh_mebeli.py:sdvinut` | `opus-mebel-tur.json:storozh_mesta=вкл` |
| Диван, кресло, кровать смотрят «правильно» | разворачивает лицо предмета на 180° (сиденья; кровать, шкаф, комод, стеллаж, тумбы, кухня — задом к стене, стул — к столу); ось кровати — по длине | TG 7763/7771, TG 8103 | `tools/scout/opus_mebel_tur.py:storona_sidenya`, `tools/scout/opus_mebel_tur.py:storona_po_tipu`, `tools/scout/opus_mebel_tur.py:os_po_dline` | `opus-mebel-tur.json:sidenya=вкл`, `opus-mebel-tur.json:storona_po_tipu=вкл` |
| Унитаз, раковина, стиральная машина, вешалка стоят задом к стене; стул смотрит на стол | разворачивает лицо этих четырёх видов на 180° задом к ближней стене; почти квадратный стул (разница сторон до 15 см) поворачивает к ближнему столу с любой из 4 сторон; перевыпуск применяет к перенесённой мебели и это, и правило сидений, 2D — тем же поворотом. Почему: нейросеть даёт место и ось, сторону не называет (сотня v18: лицом в стену унитазов 37 из 94, раковин 21 из 55, стиральных машин 25 из 40, вешалок 9 из 23; стульев боком к столу 75 из 287) | TG 5786 | `tools/scout/opus_mebel_tur.py:storona_po_tipu`, `tools/scout/opus_mebel_tur.py:perenesennaya_komnata` | `opus-mebel-tur.json:storona_po_tipu.k_stene_dop=вкл`, `opus-mebel-tur.json:storona_po_tipu.stul_4=вкл` |
| Кровать изголовьем у самой стены | кровать, оставшуюся дальше 30 см от стены, придвигает вдоль её оси вместе с тумбами (не дальше 1,5 м; под окном оставляет 20 см; не в дверь, проём и не на мебель); тумбы стоят у торцов — поворачивает кровать к ним; свой ковёр кладёт заново | TG 5768 «подушками к стене»; сдвиг с места ответа — решение директора 20.12, слова владельца о сдвиге нет | `tools/scout/opus_mebel_tur.py:prizhat_krovati`, `tools/scout/opus_mebel_tur.py:os_po_tumbam`, `tools/scout/opus_mebel_tur.py:perelozhit_kovyor` | `opus-mebel-tur.json:storona_po_tipu.prizhat=вкл` |
| У двери — товар поменьше | у места рядом с дверью выбирает модель, не залезающую в проход | TG 7754 | `tools/scout/opus_mebel_tur.py:vybrat` | `opus-mebel-tur.json:razmer_mesta=вкл` |
| Ковёр, кашпо, зеркало, декор, которых нет в ответе | добавляет декор сам | TG 7395, TG 7492/7493 | `tools/scout/opus_dekor.py:dekor_komnaty`, `tools/scout/opus_dekor.py:kovyor_mesto`, `tools/scout/opus_dekor.py:kashpo_mesto`, `tools/scout/opus_dekor.py:zerkalo` | `opus-mebel-tur.json:dekor=вкл` |
| Стулья у стола — только из ответа | достройка стульев выключена | — | `tools/scout/opus_stulya.py:dostavit` | `opus-mebel-tur.json:stulya_k_stolu=выкл` |
| Нет на плане люстр, штор, ваз, картин | на 2D не рисует подвесное и мелочь; высоты нет в ответе — берёт типовую | коробки — TG 4698/4788; список «не рисуем» — оставлено: советник за владельца 20.12 (TG 3709), ADR-0569 (п.8) | `tools/floorplan/try_etazhi.py:korobki_v_result`, `tools/floorplan/korobki.py:predmet` | `try-korobki.json:enabled=вкл` |

## Двери, окна, стены

| Что видит человек | Что делает код вместо ответа нейросети | Чьё слово | Где в коде | Выключатель |
|---|---|---|---|---|
| Двери и окна стандартной ширины | дверь → 0,7/0,8/0,9/1,2 м, окно → стандарт (правка до 10 см), панорамы от 2 м не трогает | TG 7427/7449, TG 8026 | `tools/floorplan/etazhi/podgonka_proemov.py:primenit` | `podgonka_proemov.json:enabled=вкл`, `podgonka_proemov.json:dveri=вкл`, `podgonka_proemov.json:dver_k_svobodnoj_storone=вкл`, `podgonka_proemov.json:okna=вкл` |
| Входная дверь открывается наружу | переворачивает входную дверь | TG 4267, TG 4404 | `tools/floorplan/etazhi/vhod_naruzhu.py:primenit` | `vhod_naruzhu.json:enabled=вкл`, `vhod_naruzhu.json:vsegda=вкл` |
| Дверь открыта «внутрь», если нейросеть сторону не дала | выбирает сторону сам; в 3D — как на 2D, створка открыта на 30° | TG 4627/4541; угол — TG 3922/3937 | `tools/scout/flat215-demo/index.html:trVnutr`, `tools/scout/trial_room.py:_s_vnutr` | `tur-ekran.json:dveri_kak_na_plane=вкл` |
| Фасад одной толщины | все наружные стены с окнами — по самой толстой | TG 7423 (❓107) | `tools/floorplan/etazhi/plan_to_result.py:fasad_tolshchina` | нет |
| Углы стен без щелей | заполняет стыки стен | TG 4405 | `tools/floorplan/etazhi/plan_to_result.py:corner_fills` | нет |
| Стена с толщиной, хотя нейросеть её не дала | наружная 30 см, перегородка 8, прочие 12 | оставлено: советник за владельца 20.12 (TG 3709), ADR-0569 (п.1) | `tools/floorplan/etazhi/plan_to_result.py:thick_cm` | нет |
| Пропал проём без стены или «сломанная» комната | выбрасывает проём без стены, стену короче 1 см, комнату с негодным контуром (сначала чинит); поведение сборки не менялось — оставлено; каждый выброс комнаты и проёма — строкой в итог задания (`etazhi.celostnost`: сколько и какие), у плана с выброшенной комнатой — «частично» | оставлено с журналом: советник за владельца 20.12 (TG 3709), ADR-0569 (п.2) | `tools/floorplan/etazhi/plan_to_result.py:convert_level` (счёт — `tools/floorplan/etazhi/celostnost.py:zhurnal_vybrosov`) | `try-sovetnik-0569.json:zhurnal_vybrosov=вкл` |
| Дверь и окно на 2D ровно на стене | переносит проём на ближайшую стену (бывает на 20–30 см в комнате) | оставлено: советник за владельца 20.12 (TG 3709), ADR-0569 (п.3) | `tools/scout/flat215-demo/index.html:trOpeningsOf` | нет |
| Дверь и окно в 3D на стене | ставит на ближайшую стену, у угла сдвигает; шире стены — сужает до длины стены минус 5 см (стена короче 20 см — не ставит), каждое сужение в журнале задания (`proemy_suzheny`) | «дальний не пропадает» — TG 8026; перенос и сдвиг — оставлены: советник за владельца 20.12 (TG 3709), ADR-0569 (подгонка проёма к стене); «шире стены» — сужать, не выбрасывать: советник за владельца 20.12 (TG 3709), ADR-0569 | `tools/scout/trial_room.py:poly_openings` | `trial-room.json:poly=вкл`, `trial-room.json:poly.dalnij_kak_na_2d=вкл`, `try-sovetnik-0569.json:proem_suzit_do_steny=вкл` (`proem_suzit_zapas_cm=5`, `proem_suzit_min_cm=20`) |
| Окна в 3D одной высоты | подоконник 85 см, окно 150; полотно двери до 100 см, шире 120 — две створки | оставлено: советник за владельца 20.12 (TG 3709), ADR-0569 (п.4) | `tools/scout/trial_room.py:_leaf_cm` | нет |
| Окно не выше своей стены | подрезает высоту окна в копии плана для «Посмотреть в 3D» | оставлено: советник за владельца 20.12 (TG 3709), ADR-0569 (п.4) | `tools/floorplan/etazhi/rules/proyomy-v-stene.json:_why` | `proyomy-v-stene.json:enabled=вкл` |
| Комната в 3D по контуру | упрощает контур на 1 см, из нескольких кусков берёт самый большой (поведение не менялось; число кусков и площади потерянных — в журнал задания `kuski_poteryany`; на сотне 0 комнат теряют куски) | весь контур — TG 8108; упрощение и «самый большой кусок» — оставлено: советник за владельца 20.12 (TG 3709), ADR-0569 (п.5) | `tools/scout/opus_mebel_tur.py:room_geo` (счёт — `kuski_kontura`) | `trial-room.json:ves_kontur=вкл`, `trial-room.json:true_contour=вкл`, `trial-room.json:telo_sten=вкл`, `trial-room.json:inner_floor=выкл`, `try-sovetnik-0569.json:schet_kuskov=вкл` |
| Балкон плитой с ограждением | строит балкон без стен и потолка | TG 1624 | `tools/scout/trial_bundle.py:outdoor_of` | нет |
| Ниши и куски прохода у комнаты в 3D | достраивает пристройки и стыки, которых в ответе отдельно нет | оставлено: советник за владельца 20.12 (TG 3709), ADR-0569 (п.5) | `tools/scout/trial_bundle.py:shell_of` | нет |

## Названия, площади, масштаб, высота

| Что видит человек | Что делает код вместо ответа нейросети | Чьё слово | Где в коде | Выключатель |
|---|---|---|---|---|
| «Спальня», а не «Спальня 2» | убирает номера у имён | TG 2334 (ADR-0518) | `tools/floorplan/komnaty_tablica.py:imena_bez_nomera` | `imena.json:imena_bez_nomera=вкл` |
| Имя — как написала нейросеть | строкой таблицы листа не подменяет (откатили), «A + B» не склеивает | TG 4528, TG 8108 | `tools/floorplan/try_etazhi.py:imena_po_nomeram`, `tools/floorplan/try_etazhi.py:nomera_v_result` | `imena.json:imya_iz_tablicy=выкл`, `imena.json:skleyka_po_ploshchadi=вкл` (действует только вместе с предыдущим), `imena.json:imena_v3_kak_u_opus=вкл` (имя по списку не трогать, TG 4466) |
| У комнаты без имени — название вида из словаря сборки (правка директора 20.12 00:55) | имя комнаты — слова нейросети; EN — перевод её имени (словарём). Имени нет (или EN-перевода нет) — «Спальня» / «Bedroom», вид не из словаря — «Помещение N» / «Room N»; одинаковые подписи (и подставленные, и имена нейросети) нумеруются по порядку: «Спальня», «Спальня 2», «Спальня 3», без двойного номера, руками поправленные не трогаем (правка директора 01:55); технический id человек не видит ни в списке, ни в 3D, ни на плане; `name_src` пуст; вид комнаты (`kind`) прежний | советник за владельца 20.12 (TG 3709), ADR-0569 — откат п.6 | `tools/scout/trial_bundle.py:room_titles`, `tools/scout/trial_bundle.py:_geo_titles`, `tools/scout/trial_bundle.py:imena_po_vidu` | `try-sovetnik-0569.json:imya_tolko_nejroseti=вкл` |
| Предмет без товара из каталога называется по роли и размеру | уникальное имя «Кровать 160 см · 160×200 см», при повторе «· 2»; название — не слова нейросети (в ответе предмет назван только типом) | нет слова владельца — «нет в ответе — типовое» (советник, ADR-0569) | `tools/scout/trial_bundle.py:name_items` | нет |
| Вид комнаты (кухня-гостиная, балкон) | определяет по имени и кухонной зоне | оставлено: советник за владельца 20.12 (TG 3709), ADR-0569 (п.6) | `tools/floorplan/etazhi/plan_to_result.py:guess_use` | нет |
| Примерные площади «~» сходятся с общей | пересчитывает примерные из общей площади; знак «~» ставит код, если нейросеть не поставила (`lib/trial/areas-approx.ts:recalcApprox`, TG 2635) | TG 7660/7662, TG 4402/4403/4417 | `tools/floorplan/try_etazhi.py:ploshchadi_iz_obshchej`, `tools/floorplan/try_etazhi.py:ploshchadi_v_result` | `ploshchadi-primernye.json:enabled=вкл`, `ploshchadi-primernye.json:metka_v_itoge=вкл`, `ploshchadi-primernye.json:iz_obshchej=вкл` |
| Метры по общей площади из объявления | растягивает или сжимает весь план под эту площадь | оставлено: советник за владельца 20.12 (TG 3709), ADR-0569 (п.7) | `tools/floorplan/try_etazhi.py:decide_scale`, `tools/floorplan/try_etazhi.py:obshchaya_dlya_masshtaba` | нет |
| Цифры, введённые человеком | масштаб до ±25 %, стена сдвигается до 0,5 м | TG 2364; пороги наши | `tools/floorplan/try_etazhi.py:plan_po_rukam`, `tools/floorplan/try_etazhi.py:ruki_v_result` | `plan-ruki.json:enabled=вкл` |
| Высота потолка из объявления | берёт её вместо высоты из ответа; нет нигде — типовая | оставлено: советник за владельца 20.12 (TG 3709), ADR-0569 (п.7) | `tools/floorplan/pipeline.py:apply_ceiling`, `tools/floorplan/etazhi/plan_pravila.py:s_vysotoj` | нет |

## Когда человек не видит ответ целиком

| Что видит человек | Что делает код | Чьё слово | Где в коде | Выключатель |
|---|---|---|---|---|
| «Это не план» | отказывается показывать: не план или ни одной комнаты | TG 2253, TG 2380 | `tools/floorplan/try_etazhi.py:to_result` | `ne-plan.json:kind_refusal=вкл` |
| Партнёр API получает отказ «не план» (человек /try этого не видит) | задание партнёра: «нет» читателя — отказ одним голосом, без экрана «Всё равно попробовать», генерация не списывается; задания людей /try — прежние два голоса | TG 4851 ❓306 (план partner-api-01 v4) | `tools/floorplan/etazhi/ne_plan.py:reshenie` | `ne-plan.json:partner_refusal=вкл` |
| Наложение плана на лист стоит иначе | рамка «точкой» — берёт другую привязку; сам план не меняет | оставлено: советник за владельца 20.12 (TG 3709), ADR-0569 (п.9) | `tools/floorplan/try_etazhi.py:privyazka_ne_tochka` | `privyazka_tochka.json:vkl=вкл` |
| Страница осталась прежней | «Доработать»: не публикует, только если шаг сборки оборвался по сроку или отказал (там версия до `publish` не доходит); версия, где мебелированных комнат стало меньше, **публикуется**, потеря — строка в журнал тревог директора и в его окно | советник за владельца 20.12 (TG 3709), ADR-0569 (п.9: «меньше мебели — не публикуем» заменено на «сбой шага — не публикуем»; привязка к точке — оставлена); плана агента нет — как было | `tools/floorplan/etazhi_edit.py:publish` | `try-sovetnik-0569.json:publikaciya_po_sboyu=вкл` |
| Пометки «проверено / частично» | только проверяет, план не меняет | — | `tools/floorplan/try_etazhi.py:human_guard`, `tools/floorplan/try_etazhi.py:celostnost_plana`, `tools/floorplan/try_etazhi.py:proverki_po_mestu` | `celostnost.json:enabled=вкл` |

## Есть в коде, но выключено

Включить любую — сначала слово владельца и строка выше. Запятые в ответе нейросети (битый JSON) код чинит всегда — смысл не меняется.

- Проёмы «по значкам листа»: план не дописывается (режим `pusto`), в итог идут только поля ответа. `proemy_lista.json:otkryvanie=вкл` (только этот режим), `proemy_lista.json:arka_ne_dver=выкл`; действуют лишь в режиме «по правилу», которого сейчас нет: `proemy_lista.json:vhodnaya_naruzhu=вкл`, `proemy_lista.json:opens_to_vnutrennie=вкл`, `proemy_lista.json:koridor=вкл`, `proemy_lista.json:opens_to_plana=вкл`, `proemy_lista.json:vhod_vsegda_naruzhu=выкл`, `proemy_lista.json:bez_dugi_v_komnatu=выкл`, `proemy_lista.json:mokrye_naruzhu=выкл`.
- Имена кодом (TG 4528, TG 4562): `imena.json:ulica_po_privedennoj=выкл`, `imena.json:ulica_bez_ploshchadi=выкл`, `imena.json:bez_podpisi_po_pravilam=выкл`, `imena.json:sanuzel_malenkoe=выкл`, `imena.json:dva_tualeta=выкл`; «другая квартира» — `try-pripiska.json:drugaya_kvartira=выкл`.
- Чистки плана: `chistka_otveta.json:clean_e004=выкл`, `chistka_otveta.json:clean_names=выкл`, `dver_balkona.json:enabled=выкл`, `okna_balkona.json:enabled=выкл`, `steklo_balkona.json:enabled=выкл`, `steklo_balkona.json:steklit_ograzhdenie=выкл`, `okna_odinakovye.json:enabled=выкл`, `obryvki_sten.json:enabled=выкл`, `slipshiesya_dveri.json:enabled=выкл`, `lestnica_podezda.json:enabled=выкл`.
- Подвижка стен под картинку: `steny.json:tolshchina_po_pikselyam=выкл`, `podtyazhka.json:vkl_a=выкл`, `podtyazhka.json:vkl_b=выкл`, `podtyazhka.json:vkl_b_vida=выкл`, `podtyazhka.json:vkl_b_polosa=выкл`, `podtyazhka.json:vkl_tochki=выкл`, `podtyazhka.json:vkl_shag0=выкл`, `podtyazhka.json:vkl_forma_lestnica=выкл`, `podtyazhka.json:vkl_plastilin_ne_pri_mimo=выкл`, `podtyazhka.json:vkl_mesto_po_granyam=выкл`, `plastilin.json:vkl_plastilin=выкл`, `plastilin.json:vkl_pl_proem_bez_povorota=выкл`, `podgonka_vershin.json:vkl_podgonka=выкл`.
- Выпрямление и поиск формы: `vypryamlenie.json:vkl_vypryamlenie=выкл`, `vypryamlenie.json:vkl_forma_b=выкл`, `vypryamlenie.json:vkl_forma_v=выкл`, `vypryamlenie.json:vkl_poisk_formy=выкл`, `vypryamlenie.json:vkl_izgib=выкл`, `vypryamlenie.json:vkl_forma_b2=выкл`, `vypryamlenie.json:vkl_shirokij_start=выкл`.
- Судьи и второй проход: `sudya_balkony.json:vkl_tonkaya=выкл`, `sudya_balkony.json:vkl_privyazka=выкл`, `sudya_balkony.json:vkl_okno=выкл`, `sudya_balkony.json:vkl_fon=выкл`, `vybor_ab.json:vkl_sajt_mimo=выкл`, `vybor_ab.json:vkl_vybor_grupp=выкл`, `figura_graf.json:vkl_graf=выкл`, `try-vtoroj-prohod.json:vtoroj_prohod=выкл`.
- Дорога листа через эти шаги: `tools/floorplan/try_etazhi.py:plan_po_pravilam`, `tools/floorplan/try_etazhi.py:tolshchina_po_pikselyam`, `tools/floorplan/try_etazhi.py:podtyazhka_sten`, `tools/floorplan/try_etazhi.py:proemy_po_listu`, `tools/floorplan/try_etazhi.py:proemy_v_result`, `tools/floorplan/try_etazhi.py:dk_v_result`, `tools/floorplan/etazhi/plan_pravila.py:primenit`.

## Девять самовольных — решение (советник за владельца 20.12, TG 3709, ADR-0569)

Решил советник за владельца (`~/remlab-logs/sovetnik/otvet-common-1.md`); по каждому пункту — свой выключатель в `tools/scout/rules/try-sovetnik-0569.json` и своя строка реестра правил.

| № | Что | Решение | Выключатель |
|---|---|---|---|
| 1 | Толщина стены, когда нейросеть не дала | оставлено (типовая) | — |
| 2 | Выброс проёма без стены и негодной комнаты | оставлено + журнал выбросов в итог задания (сколько и какие), у плана с выброшенной комнатой — «частично» | `zhurnal_vybrosov` |
| 3 | Перенос проёма на линию стены (2D) и на ближайшую стену со сдвигом (3D) | перенос и сдвиг оставлены; проём шире стены сужается до длины стены минус 5 см, не выбрасывается | `proem_suzit_do_steny` |
| 4 | Стандартные высоты окон и ширина створок; подрезка окна по стене | оставлено | — |
| 5 | Упрощение контура на 1 см; пристройки и стыки | оставлено + счёт потерянных кусков контура (на сотне 0) | `schet_kuskov` |
| 6 | Имя комнате без имени; вид комнаты по имени | имя — откат: имя только от нейросети, EN — её перевод; нет имени → название вида из словаря («Спальня», «Спальня 2», «Помещение N»), id не показываем (правка директора 20.12 00:55); вид комнаты оставлен | `imya_tolko_nejroseti` |
| 7 | Масштаб по общей площади; высота потолка из объявления | оставлено | — |
| 8 | Что не рисуется на 2D коробками | оставлено | — |
| 9 | Другая привязка при рамке «точкой»; отказ публиковать версию с меньшей мебелью | привязка оставлена; «меньше мебели — не публикуем» заменено на «сбой шага — не публикуем» (потеря — журнал и тревога директору) | `publikaciya_po_sboyu` |
