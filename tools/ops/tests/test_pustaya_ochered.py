"""Z436 (r14): пустая очередь при недоделанном направлении (владелец TG 1084: «задач почти нет, а направления не 100 %») —
obhod_rabochie.pustaya_ochered: очередь направления пуста + по сводке < 100 % + в файле сверки napr-K.md пункты «не начато» без «ждёт владельца» → пинок ведущему «положи в очередь: пункты …»;
пуста ещё 20 мин после пинка → ❗ директору; очередь непуста / 100 % / пунктов нет / «ждёт владельца» → тишина. Только tmp-база (OCHERED_DB) и подставной zapusk, без ssh."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402


@pytest.fixture(autouse=True)
def okruzhenie(tmp_path, monkeypatch):
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'o.sqlite'))
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))


VED = {1: ('router', 'рабочие:r13'), 2: ('algor', 'work:remlab-a2'), 3: ('common', 'common:remlab-c2'), 4: ('common', 'common:remlab-c1'), 5: ('router', 'рабочие:r12'),
       6: ('common', 'common:remlab-c3'), 7: ('algor', 'work:remlab-a5')}
T0 = 1_800_000_000
SVODKA = ('Сводка 30.12\n\n1. ИИ-директор (r13) — 88 %: Z421\n2. 3D-модели (a2) — 58 %: x\n3. Кабинет (c2) — 100 %: готово\n4. Выкладка (c1) — 66 %: y\n'
          '5. Новый try (r12) — 18 %: z\n6. Azure (c3) — 0 % в main: w\n7. Конвейер (a5) — 64 %: v\n')
SVERKA2 = '# сверка 2\n| 1 | перенос e2e тур 3D | не начато |\n| 2 | правило Н17 | сделано |\n- п.3 фактуры Табия — не начато, ждёт владельца\n- п.4 Астра с фото: не начато\n'


def _zapas(**gotovye):
    """zapas() по tmp-базе: gotovye={napr: сколько готовых задач}."""
    c = Q.otkryt()
    for n, k in gotovye.items():
        for i in range(k):
            Q.dobavit(c, f'Z{900 + 10 * n + i}', n, kto='x', teper=T0)
    return Q.zapas(c)


class Zapusk:
    def __init__(self, rc=0):
        self.vyzovy, self.rc = [], rc

    def __call__(self, m, kom, vhod):
        self.vyzovy.append((m, kom))
        return self.rc


# ---------- разбор ----------

def test_procenty_iz_svodki():
    assert O.procenty_napravlenij(SVODKA) == {1: 88, 2: 58, 3: 100, 4: 66, 5: 18, 6: 0, 7: 64}
    assert O.procenty_napravlenij('') == {} and O.procenty_napravlenij(None) == {}


SVODKA_NOVAYA = ('Сводка 30.12, среда 11:25 (Лондон)\n\n1. ИИ-директор (r13) — в main 11 из 23: Z421 в main 10:57\n2. 3D-модели (a2) — 67 ждут «принято» владельца; фактура пропущена\n'
                 '3. Кабинет (c2) — в main 15 из 44: ЛК без ключа\n4. Выкладка (c1) — в main 14 из 14: всё\n5. Новый try (r12) — 18 %: z\n6. Azure (c3) — в main 0 из 0\n')


def test_procenty_iz_novogo_formata_svodki():
    """30.12 11:25 сводка перешла с «— 88 %» на «— в main 11 из 23»: берём оба вида; строка без числа — процент неизвестен (в словаре нет)."""
    assert O.procenty_napravlenij(SVODKA_NOVAYA) == {1: 47, 3: 34, 4: 100, 5: 18}


def test_procent_neizvesten_vse_ravno_signal():
    z, sost = Zapusk(), {}
    r = O.pustaya_ochered(_zapas(), {}, {2: SVERKA2}, VED, z, sost, T0)
    assert len(r) == 1 and r[0]['pct'] is None and r[0]['pct_t'] == 'не 100 %' and 'не 100 % (сводка)' in z.vyzovy[0][1]
    d = O.pustaya_ochered(_zapas(), {}, {2: SVERKA2}, VED, z, sost, T0 + 21 * 60)[0]['dir']
    assert d and 'при не 100 %:' in d
    assert O.pustaya_ochered(_zapas(), {4: 100}, {4: '1. выкладка не начато'}, VED, Zapusk(), {}, T0) == []         # 100 % — тишина


def test_punkty_ne_nachato_bez_zhdet_vladelca():
    p = O.punkty_ne_nachato(SVERKA2)
    assert len(p) == 2 and 'перенос e2e тур 3D' in p[0] and 'Астра с фото' in p[1]
    assert not any('Табия' in x for x in p)                                          # «ждёт владельца» — не наш пункт
    assert O.punkty_ne_nachato('1. ждёт слова владельца: не начато') == []
    assert O.punkty_ne_nachato('1. Не начата выкладка')[0].startswith('Не начата')
    assert O.punkty_ne_nachato('') == [] and O.punkty_ne_nachato(None) == []
    assert len(O.punkty_ne_nachato('\n'.join(f'{i + 1}. пункт не начато' for i in range(12)))) == O.PUSTO_PUNKTOV
    dlinnyj = O.punkty_ne_nachato('1. ' + 'x' * 200 + ' не начато')[0]
    assert len(dlinnyj) == 91 and dlinnyj.endswith('…')


@pytest.mark.parametrize('stroka', [
    '1. Паспорт П-034 | не начато → в очередь Z163-pasport-v-bank',
    '1. s5 экран «Ссылки» → НЕ НАЧАТО→Z177-q6 (макет)',
    '1. Кадры RU/EN → не начато → положено Z441',
    '1. +Б Управление → НЕ НАЧАТО→ОЧЕРЕДЬ Z433',
    '1. Размер кодом → не начато и не планируется',
    '1. Размер — не начато: решает владелец',
    '1. Модель → не начато, ждёт слова владельца',
])
def test_punkt_uzhe_v_ocheredi_ili_ne_nash_ne_schitaetsya(stroka):
    assert O.punkty_ne_nachato(stroka) == []
    assert len(O.punkty_ne_nachato(stroka + '\n2. ещё пункт: не начато')) == 1                   # соседний пункт без отметки — остаётся


def test_razbor_sverki():
    vyvod = '=== NAPR 2.md\n' + SVERKA2 + '=== NAPR 4.md\n1. пункт не начато\n=== SVODKA\n' + SVODKA
    pct, sv = O.razbor_sverki(vyvod)
    assert pct[2] == 58 and set(sv) == {2, 4} and 'e2e' in sv[2] and 'не начато' in sv[4]
    assert O.razbor_sverki('') == ({}, {})


# ---------- пинок ведущему ----------

def test_pustaya_ochered_pinok_vedushchemu():
    z, sost = Zapusk(), {}
    rows = O.pustaya_ochered(_zapas(), {2: 58}, {2: SVERKA2}, VED, z, sost, T0)
    assert len(rows) == 1 and rows[0]['napr'] == 2 and rows[0]['itog'] == 'отправлено' and rows[0]['dir'] is None
    assert len(z.vyzovy) == 1 and z.vyzovy[0][0] == 'algor' and 'work:remlab-a2' in z.vyzovy[0][1]       # ведущему №2
    kom = z.vyzovy[0][1]
    assert 'положи в очередь' in kom and 'перенос e2e тур 3D' in kom and '58 %' in kom and 'TG 1084' in kom
    assert 'Табия' not in kom and 'Астра с фото' in kom                                      # все пункты «не начато», а не только первый
    assert sost['pust 2']['pinok'] == T0


def test_pinok_ne_chashe_raza_v_chas_a_potom_snova():
    z, sost = Zapusk(), {}
    O.pustaya_ochered(_zapas(), {2: 58}, {2: SVERKA2}, VED, z, sost, T0)
    r = O.pustaya_ochered(_zapas(), {2: 58}, {2: SVERKA2}, VED, z, sost, T0 + 10 * 60)
    assert len(z.vyzovy) == 1 and r[0]['itog'] == 'недавно пинали'
    O.pustaya_ochered(_zapas(), {2: 58}, {2: SVERKA2}, VED, z, sost, T0 + 61 * 60)
    assert len(z.vyzovy) == 2


def test_cherez_20_min_direktoru():
    z, sost = Zapusk(), {}
    O.pustaya_ochered(_zapas(), {2: 58}, {2: SVERKA2}, VED, z, sost, T0)
    r = O.pustaya_ochered(_zapas(), {2: 58}, {2: SVERKA2}, VED, z, sost, T0 + 19 * 60)
    assert r[0]['dir'] is None
    r = O.pustaya_ochered(_zapas(), {2: 58}, {2: SVERKA2}, VED, z, sost, T0 + 20 * 60)
    d = r[0]['dir']
    assert d and d.startswith('❗ очередь направления 2 пуста уже 20 мин при 58 %') and 'перенос e2e тур 3D' in d and 'и ещё 1' in d
    assert 'ВЗЯЛ' not in d and 'ВЫДАЧА' not in d                                         # урок Z421 п.3: строка про это не адрес окна


def test_posle_povtornogo_pinka_direktor_snova_cherez_20_min():
    z, sost = Zapusk(), {}
    O.pustaya_ochered(_zapas(), {2: 58}, {2: SVERKA2}, VED, z, sost, T0)
    assert O.pustaya_ochered(_zapas(), {2: 58}, {2: SVERKA2}, VED, z, sost, T0 + 61 * 60)[0]['dir'] is None          # только что пинали снова — отсчёт заново
    assert O.pustaya_ochered(_zapas(), {2: 58}, {2: SVERKA2}, VED, z, sost, T0 + 70 * 60)[0]['dir'] is None
    assert 'пуста уже 20 мин' in O.pustaya_ochered(_zapas(), {2: 58}, {2: SVERKA2}, VED, z, sost, T0 + 81 * 60)[0]['dir']


def test_pinok_ne_doshel_direktoru_ot_pervogo_zamera():
    z, sost = Zapusk(rc=5), {}                                                           # окно занято (код 5) — пинок не дошёл
    r = O.pustaya_ochered(_zapas(), {2: 58}, {2: SVERKA2}, VED, z, sost, T0)
    assert r[0]['itog'] == 'не дошло (код 5)' and 'pinok' not in sost['pust 2']
    assert O.pustaya_ochered(_zapas(), {2: 58}, {2: SVERKA2}, VED, z, sost, T0 + 5 * 60)[0]['dir'] is None                # 5 мин молчания — рано
    r = O.pustaya_ochered(_zapas(), {2: 58}, {2: SVERKA2}, VED, z, sost, T0 + 21 * 60)
    assert r[0]['dir'] and len(z.vyzovy) == 3                                           # и 21 мин молчания — директору, и пинок повторяется


# ---------- когда молчим ----------

def test_ochered_ne_pusta_molchim():
    z, sost = Zapusk(), {}
    assert len(O.pustaya_ochered(_zapas(), {2: 58}, {2: SVERKA2}, VED, z, sost, T0)) == 1                                       # контроль: пустая — строка есть
    c = Q.otkryt()
    Q.dobavit(c, 'Z950', 2, kto='x', teper=T0)
    zz = Zapusk()
    assert O.pustaya_ochered(Q.zapas(c), {2: 58}, {2: SVERKA2}, VED, zz, {}, T0) == [] and zz.vyzovy == []


def test_vozvrashchennaya_tozhe_zapas():
    c = Q.otkryt()
    Q.dobavit(c, 'Z951', 2, kto='x', teper=T0)
    Q.vzyat(c, 'a2', napr=2, teper=T0)
    Q.sdat(c, 'Z951', 'a2', 'сделано')
    Q.vernut(c, 'Z951', 'ведущий', 'доработать')
    zz = Zapusk()
    assert O.pustaya_ochered(Q.zapas(c), {2: 58}, {2: SVERKA2}, VED, zz, {}, T0) == [] and zz.vyzovy == []


def test_vzyataya_zadacha_ne_zapas_ochered_pusta():
    c = Q.otkryt()
    Q.dobavit(c, 'Z952', 2, kto='x', teper=T0)
    Q.vzyat(c, 'a2', napr=2, teper=T0)                                                    # единственная взята: готовых нет → очередь пуста
    zz = Zapusk()
    assert len(O.pustaya_ochered(Q.zapas(c), {2: 58}, {2: SVERKA2}, VED, zz, {}, T0)) == 1 and len(zz.vyzovy) == 1


@pytest.mark.parametrize('pct,sverka', [({2: 100}, {2: SVERKA2}), ({2: 58}, {2: 'всё сделано'}), ({2: 58}, {2: '1. не начато, ждёт владельца'}), ({2: 58}, {})])
def test_ne_povod_molchim(pct, sverka):
    z, sost = Zapusk(), {'pust 2': {'t': T0 - 3600, 'pinok': T0 - 3600}}
    assert O.pustaya_ochered(_zapas(), pct, sverka, VED, z, sost, T0) == [] and z.vyzovy == []
    assert 'pust 2' not in sost                                                           # счёт сброшен: направление снова в норме


def test_vedushchij_ne_opredelen():
    z, sost = Zapusk(), {}
    r = O.pustaya_ochered(_zapas(), {2: 58}, {2: SVERKA2}, {k: v for k, v in VED.items() if k != 2}, z, sost, T0)
    assert r[0]['itog'] == 'ведущий не определён' and z.vyzovy == []


def test_suho_nichego_ne_shlyot_i_ne_pishet():
    z, sost = Zapusk(), {}
    r = O.pustaya_ochered(_zapas(), {2: 58}, {2: SVERKA2}, VED, z, sost, T0, suho=True)
    assert len(r) == 1 and r[0]['dir'] is None and z.vyzovy == [] and sost == {}
    sost2 = {'pust 2': {'t': T0 - 3600}}
    r = O.pustaya_ochered(_zapas(), {2: 58}, {2: SVERKA2}, VED, z, sost2, T0, suho=True)
    assert r[0]['dir'] is None and sost2 == {'pust 2': {'t': T0 - 3600}}


def test_dva_napravleniya_nezavisimo():
    z, sost = Zapusk(), {}
    r = O.pustaya_ochered(_zapas(), {2: 58, 4: 66}, {2: SVERKA2, 4: '1. выкладка не начато'}, VED, z, sost, T0)
    assert [x['napr'] for x in r] == [2, 4] and {m for m, _ in z.vyzovy} == {'algor', 'common'}


def test_stroka_direktoru_bez_slov_vzyal_vydacha():
    """Строка директору не содержит слов, по которым hod_pro_okno/zhdu_do/vydacha_v_hod приняли бы её за адрес окна (урок Z421 п.3)."""
    z, sost = Zapusk(), {}
    O.pustaya_ochered(_zapas(), {2: 58}, {2: SVERKA2}, VED, z, sost, T0)
    d = O.pustaya_ochered(_zapas(), {2: 58}, {2: SVERKA2}, VED, z, sost, T0 + 25 * 60)[0]['dir']
    assert d and not any(w in d.upper() for w in ('ВЗЯЛ', 'ВЫДАЧА', 'СДАЛ', 'СДАНО', 'ЖДУ '))
    assert not O.zhdu_do('[10:00] ИИ-директор ' + d, 'a2', T0)                          # слов «ЖДУ … до ЧЧ:ММ» нет — ни окну a2, ни ведущему


# ---------- обёртка ----------

def test_obertka_oshibka_chteniya_ne_ronyaet_obkhod():
    rows, osh = O.pustaya_ochered_obhoda(None, lambda m, k, v: (1, ''), VED, {}, T0)
    assert rows == [] and osh and 'не прочитаны' in osh


def test_obertka_polnyj_put(monkeypatch):
    vyvod = '=== NAPR 2.md\n' + SVERKA2 + '=== SVODKA\n' + SVODKA
    z = Zapusk()
    rows, osh = O.pustaya_ochered_obhoda(z, lambda m, k, v: (0, vyvod), VED, {}, T0)
    assert osh is None and [r['napr'] for r in rows] == [2] and len(z.vyzovy) == 1            # остальные направления — без файлов сверки
    rows, osh = O.pustaya_ochered_obhoda(None, lambda m, k, v: (0, vyvod), VED, {}, T0, suho=True)
    assert osh is None and len(rows) == 1


def test_obertka_proizvolnaya_oshibka(monkeypatch):
    def plokho(m, k, v):
        raise RuntimeError('сеть')
    rows, osh = O.pustaya_ochered_obhoda(None, plokho, VED, {}, T0)
    assert rows == [] and 'RuntimeError' in osh


def test_komanda_sverki_ischet_papku_i_svodku():
    assert 'napr-[1-7].md' in O.SVERKA_KOM and 'svodka-obhoda.md' in O.SVERKA_KOM and 'T-*-sverka' in O.SVERKA_KOM


def test_zapas_tekst_govorit_pro_signal(capsys):
    Q.otkryt()
    Q.main(['zapas'])
    out = capsys.readouterr().out
    assert 'Z436' in out and 'не придумываем' in out and 'не повод придумывать работу' not in out


# ---------- Z436 по глазу r13 (30.12 11:30): настоящие строки файлов сверки и занятое окно ведущего ----------

from test_obhod_rabochie import fake_tmux, vypolnit  # noqa: E402,F401

# строки скопированы из файла napr-K.md сверки ведущих (папка T-… сверки, 30.12) (30.12 11:20; длинные хвосты обрезаны)
NAPR1 = ('Ответ на вопрос владельца «очереди пусты — сделано или не положено»: у №1 сделано и принято 6 задач сегодня; не начатое положено в очередь\n'
         '5. Слово владельца не теряется, без ответа 2 ч — напоминание → код napr-napomni в main, НО расписания на router нет → не начато → в очередь Z180-f2-napomni-raspisanie\n'
         '- правки vydacha-vkl (10 пунктов r14) → не начато → в очередь Z180-f2-vkl-pravki.\n'
         'Пунктов 23: в main 11 (цели 4 + фаза 2: 7), ждёт заливки 1 (nomera), в работе 1, не начато → в очередь 4 (napomni-raspisanie, vkl-pravki, pauza-vzyata, du-mb)\n')
NAPR2 = ('| 5 | Паспорт P-034: Н1–Н16, п.15 → банк | не начато → в очередь Z163-pasport-v-bank |\n'
         '| 9 | Остальные «не видно»: n52 n58 n59 n60 n65 n66, затем n49 n55 n61 (Z163-fix-zerno) | не начато: зависит от автопроверки (12:30), у меня, выдам c7 |\n'
         'Итог: пунктов 22 · в main 0 · ждёт заливки 1 · в работе 4 (3, 6, 7, 8) · не начато 5: в очередь 4 (5, 10, 15, 20) + п.9 держу у себя\n')
NAPR3 = ('Метки: **MAIN** — в origin/main (SHA); **ЗАЛИВКА** — ждёт c1; **НЕ НАЧАТО→Z…** — положено в очередь №3; **ВЛАДЕЛЕЦ** — решает владелец\n'
         '27. s4 `GET /api/usage/admin` (a11, 772bf27a8) → ПРИЁМКА не назначена → НЕ НАЧАТО→Z177-q5 (чужой глаз)\n'
         '32. Шаги § 6 плана (2а воркер стенда, 2б вебхук, 3 тесты негатива) → НЕ НАЧАТО; 2а ждёт директора (sudo-лист `sudo-n58.sh`)\n'
         '## ИТОГО: пунктов 44 · в main 15 · ждёт заливки 2 · не начато → в очередь 6 (Z177-q5…q9) · ждёт владельца 9 · не начато, ждёт директора\n')
NAPR4 = ('5. CI не копит анонимные тома docker (881 том ≈ 53 ГБ за 6 дней; Z420: `--tmpfs` для postgres в ci.yml) → **не начато → в очереди кодом №4: Z420** (приор 1; готова)\n'
         'Пунктов 23 (из них сверка/справочные 2 — п.8 и п.20). В main — 14; не начато → в очередь —\n')
NAPR5 = ('15. Кадры /try RU/EN (DEF-2812-003, «кадры RU/EN ещё не сняты») → **не начато → положено Z441**.\n'
         'Пунктов 17: в main 6 (1, 2 без iPhone, 3, 4, 5, 9-замер) · ждёт заливки 5 · не начато → в очередь 3 (14, 15, 16: Z440, Z441, Z442)\n')
NAPR6 = ('17. Автоматическая смена размера кодом → не начато и не планируется: владелец решает размер сам (меняем только по слову).\n'
         '23. Z164 один служебный бот (кнопка «выложить на сайт», тревоги): план готов, в main не найден; код — отдельное слово владельца (❓482 да — один бот), не начато.\n'
         '- Не начато → в очередь: 1 (20: тесты среды → Z447; restore-drill из 20 уже в пункте 3).\n'
         '- Не начато и не в очереди: 2 (17 — не планируется, размер решает владелец; 23 — нужно слово владельца на код).\n')
NAPR7 = ('Метки: **MAIN** (SHA) · **ЗАЛИВКА** (очередь c1 №) · **ПРИЁМКА** · **РАБОТА** (окно) · **НЕ НАЧАТО→ОЧЕРЕДЬ** (Z) · **ВЛАДЕЛЕЦ/ДИРЕКТОР** (что именно).\n'
         '5. Д5 Источник размеров (MCP: тест считает пустой ответ годным) → НЕ НАЧАТО, ждёт ДИРЕКТОРА/направления №2: «кто главнее — правило владельца или старый тест»\n'
         '9. Д9 Вырезка и фото → ворота MAIN (Z191 d5b8a17aa); листы «исходник–маска–результат» НЕ НАЧАТО → ОЧЕРЕДЬ Z432.\n'
         'Пунктов 35 = в main 10 (пп. 2, 3, 4, 10, 12, 13, 14 + зелёные дороги D01, D02, D04) · ждёт заливки/стенда 2 · в работе (о\n')


def test_nastoyashchie_stroki_sverki_bez_itogov_legendy_i_polozhennogo():
    """Итоговые строки («Пунктов N», «Итог», «ИТОГО», «- Не начато → …»), легенда («Метки»), пункты уже в очереди (в очередь/в очереди кодом/положено/→Z…), «не планируется», слово владельца — не пункты."""
    assert O.punkty_ne_nachato(NAPR1) == [] and O.punkty_ne_nachato(NAPR4) == [] and O.punkty_ne_nachato(NAPR5) == [] and O.punkty_ne_nachato(NAPR6) == []
    p2 = O.punkty_ne_nachato(NAPR2)
    assert len(p2) == 1 and p2[0].startswith('Остальные «не видно»')
    p3 = O.punkty_ne_nachato(NAPR3)
    assert len(p3) == 1 and p3[0].startswith('Шаги § 6 плана')
    p7 = O.punkty_ne_nachato(NAPR7)
    assert len(p7) == 1 and p7[0].startswith('Д5 Источник размеров')


def test_stroka_bez_nomera_punkta_ne_punkt():
    assert O.punkty_ne_nachato('Остаток: не начато много') == [] and O.punkty_ne_nachato('Метки: НЕ НАЧАТО') == []
    assert len(O.punkty_ne_nachato('| 7 | кадры | не начато |')) == 1 and len(O.punkty_ne_nachato('- кадры не начато')) == 1 and len(O.punkty_ne_nachato('12) кадры не начато')) == 1


BUSY = '✢ Manifesting… (3m 4s · ↓ 3.6k tokens)\n❯ '
COMPACT = '✻ Compacting conversation… (esc to interrupt)\n❯ '


def test_zanyatoe_okno_vedushchego_poluchaet_pinok(fake_tmux):
    """r13 (kod5): ведущему «занято» не помеха — иначе ступень «пустая очередь» не доходит так же, как не доходила ступень простоя."""
    log = fake_tmux['tmp'] / 'tmux.log'
    sost = {}

    def zapusk(m, kom, vhod=''):
        return vypolnit(fake_tmux, kom, okna='work:remlab-a2', pane=BUSY)

    r = O.pustaya_ochered(_zapas(), {2: 58}, {2: SVERKA2}, VED, zapusk, sost, T0)
    assert r[0]['itog'] == 'отправлено' and sost['pust 2']['pinok'] == T0
    assert 'send-keys -t work:remlab-a2 -l' in log.read_text(encoding='utf-8')


def test_szhatie_konteksta_vedushchego_meshaet_kod_5(fake_tmux):
    sost = {}

    def zapusk(m, kom, vhod=''):
        return vypolnit(fake_tmux, kom, okna='work:remlab-a2', pane=COMPACT)

    r = O.pustaya_ochered(_zapas(), {2: 58}, {2: SVERKA2}, VED, zapusk, sost, T0)
    assert r[0]['itog'] == 'не дошло (код 5)' and 'pinok' not in sost['pust 2']


def test_itogovaya_stroka_s_markerom_ne_punkt():
    """Строка с маркером списка, но по смыслу итог/легенда («- Пунктов 23: …», «1. Итог: …», «- Не начато и не в очереди: 2 …») — не пункт."""
    for t in ("- Пунктов 23: не начато 4", "1. Итог: не начато 3", "- Запас очереди: не начато 2", "- Легенда: не начато", "- Метки: НЕ НАЧАТО", "- Не начато и не в очереди: 2 (пункты 17 и 23)", "1. **Итого** не начато 5"):
        assert O.punkty_ne_nachato(t) == [], t
    assert len(O.punkty_ne_nachato("- Итоговый отчёт не начато")) == 0 and len(O.punkty_ne_nachato("- Кадры /try: не начато")) == 1
