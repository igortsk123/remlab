"""Z180-n1 (TG 7616/7617): сессии Astra по направлениям — astra-napravlenie.sh и kontekst_napravleniya.py. Без сети: вместо codex и учёта расхода — заглушки в папке ASTRA_D.
Проверяем: замки разных N не мешают друг другу и общему .zamok; второй вопрос того же N — «СТОП»; контекст вставляется только в первый вопрос (нет id сессии);
потолок денег (pered ≠ 0) останавливает до вызова; --proba ничего не пишет и не вызывает; контекст собирается по задачам своего направления."""
import fcntl
import os
import re
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ASTRA = os.path.abspath(os.path.join(HERE, '..', '..', 'direktor', 'astra'))
SH = os.path.join(ASTRA, 'astra-napravlenie.sh')
sys.path.insert(0, ASTRA)
import kontekst_napravleniya as K  # noqa: E402

CODEX = '''import os, sys
d = os.path.dirname(os.path.abspath(__file__))
open(os.path.join(d, 'vyzovy.txt'), 'a').write(os.environ.get('ASTRA_SESSIYA', '') + ' ' + os.environ.get('ASTRA_EFFORT', '') + '\\n')
vopros, papka = sys.argv[1], sys.argv[2]
os.makedirs(papka, exist_ok=True)
open(os.path.join(d, 'vopros-' + os.environ['ASTRA_SESSIYA'] + '.txt'), 'a').write(open(vopros, encoding='utf-8').read() + '\\n=====\\n')
open(os.path.join(papka, 'otvet.md'), 'w').write('🟢 ответ-заглушка\\n')
idf = os.path.join(d, 'sessii', os.environ['ASTRA_SESSIYA'] + '.id')
if not os.path.isfile(idf):
    os.makedirs(os.path.dirname(idf), exist_ok=True)
    open(idf, 'w').write('thread-' + os.environ['ASTRA_SESSIYA'] + '\\n')
print('codex rc = 0')
'''
RASHOD = '''import os, sys
d = os.path.dirname(os.path.abspath(__file__))
open(os.path.join(d, 'rashod.txt'), 'a').write(' '.join(sys.argv[1:]) + '\\n')
if sys.argv[1:2] == ['pered'] and os.path.isfile(os.path.join(d, 'potolok')):
    print('СТОП: потолок (заглушка)')
    sys.exit(1)
if sys.argv[1:2] == ['posle']:
    print('расход: вход 1, выход 1, около 0.000 долл. (заглушка)')
'''
ZADACHI = ('Z10\tПроцесс\tсвой директор\t40\tдело директора\t7001\tгде10\t\t1\n'
           'Z20\tПокраска\tсвоя покраска\t60\tдело покраски\t7002\tгде20\t\t2\n'
           'Z21\tПокраска\tзакрытая покраска\t100\tсделано\t7003\tгде21\t\t2\n'
           'Z30\tЛК\tчужой ЛК\t10\tдело ЛК\t7004\tгде30\t\t3\n')
SHAPKA = '# НАПРАВЛЕНИЯ сводки (владелец TG 5830): 1 ИИ директор · 2 покраска моделей · 3 ЛК · 4 API · 5 новый try · 6 Azure контроль расходов. Стенд — в «5»\n'
SLOVA = ('# учёт\n'
         '28.12 10:00\tTG 1 владелец\t«про директора» Z10 в работе\n'
         '28.12 10:05\tTG 2 владелец\t«про покраску» Z20, ещё Z200 не наше\n'
         '28.12 10:06\tTG 3 владелец\t«про ЛК» Z30\n'
         '28.12 10:07\tTG 4 владелец\t«про закрытое» Z21-n2\n')


@pytest.fixture
def mir(tmp_path):
    d = tmp_path / 'codex-azure'
    d.mkdir()
    (d / 'astra-codex.py').write_text(CODEX, encoding='utf-8')
    (d / 'astra-rashod.py').write_text(RASHOD, encoding='utf-8')
    envf = tmp_path / 'azure.env'
    envf.write_text('', encoding='utf-8')
    kont = tmp_path / 'kontekst'
    kont.mkdir()
    for n in '1', '2':
        (kont / f'kontekst-napr{n}.md').write_text(f'KONTEKST-NAPRAVLENIYA-{n}\n', encoding='utf-8')
    v = tmp_path / 'vopros.md'
    v.write_text('СКАЖИ-ЧТО-ВИДИШЬ\n', encoding='utf-8')
    papki = tmp_path / 'papki'
    for imya, tekst in (('zadachi.tsv', ZADACHI), ('glavnye-zadachi.txt', SHAPKA), ('slova-uchet.txt', SLOVA)):
        (tmp_path / imya).write_text(tekst, encoding='utf-8')
    env = dict(os.environ, ASTRA_D=str(d), ASTRA_ENVF=str(envf), ASTRA_KONTEKST=str(kont), ASTRA_PAPKI=str(papki), HOME=str(tmp_path),
               ASTRA_ZADACHI=str(tmp_path / 'zadachi.tsv'), ASTRA_SHAPKA=str(tmp_path / 'glavnye-zadachi.txt'), ASTRA_SLOVA=str(tmp_path / 'slova-uchet.txt'), ASTRA_DELENIE='')
    return dict(d=d, kont=kont, v=v, papki=papki, env=env, tmp=tmp_path)


def zapusk(mir, *a, env=None):
    return subprocess.run(['bash', SH, *a], capture_output=True, text=True, env=env or mir['env'], timeout=60)


def test_skript_bash_sintaksis():
    assert subprocess.run(['bash', '-n', SH]).returncode == 0


def test_pervyj_vopros_vstavlyaet_kontekst_vtoroj_net(mir):
    r1 = zapusk(mir, '1', str(mir['v']))
    assert r1.returncode == 0, r1.stdout + r1.stderr
    assert 'ответ:' in r1.stdout and 'расход:' in r1.stdout
    q1 = (mir['d'] / 'vopros-napr1.txt').read_text(encoding='utf-8')
    assert 'KONTEKST-NAPRAVLENIYA-1' in q1 and 'СКАЖИ-ЧТО-ВИДИШЬ' in q1
    assert q1.index('KONTEKST-NAPRAVLENIYA-1') < q1.index('СКАЖИ-ЧТО-ВИДИШЬ')
    assert (mir['d'] / 'sessii' / 'napr1.id').is_file()
    r2 = zapusk(mir, '1', str(mir['v']))
    assert r2.returncode == 0, r2.stdout + r2.stderr
    q = (mir['d'] / 'vopros-napr1.txt').read_text(encoding='utf-8').split('=====\n')
    assert 'KONTEKST-NAPRAVLENIYA-1' in q[0] and 'KONTEKST' not in q[1] and 'СКАЖИ-ЧТО-ВИДИШЬ' in q[1]       # контекст — только в первом
    assert (mir['d'] / 'vyzovy.txt').read_text().split() == ['napr1', 'medium', 'napr1', 'medium']


def test_sessii_raznyh_napravlenij_otdelny(mir):
    assert zapusk(mir, '1', str(mir['v'])).returncode == 0
    assert zapusk(mir, '2', str(mir['v'])).returncode == 0
    q2 = (mir['d'] / 'vopros-napr2.txt').read_text(encoding='utf-8')
    assert 'KONTEKST-NAPRAVLENIYA-2' in q2 and 'KONTEKST-NAPRAVLENIYA-1' not in q2      # у второго — свой контекст, чужой не попал
    assert (mir['d'] / 'sessii' / 'napr1.id').read_text() != (mir['d'] / 'sessii' / 'napr2.id').read_text()


def test_zamki_raznyh_N_ne_meshayut_odin_N_stop(mir):
    zam = open(mir['d'] / '.zamok-napr1', 'a')
    fcntl.flock(zam, fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        r_same = zapusk(mir, '1', str(mir['v']))
        assert r_same.returncode == 1 and 'СТОП' in r_same.stdout
        assert not (mir['d'] / 'vyzovy.txt').exists()                                  # до Astra дело не дошло
        r_other = zapusk(mir, '2', str(mir['v']))
        assert r_other.returncode == 0, r_other.stdout + r_other.stderr               # другое направление идёт, пока первое занято
    finally:
        zam.close()


def test_obshchij_zamok_ne_meshaet(mir):
    obsh = open(mir['d'] / '.zamok', 'a')
    fcntl.flock(obsh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        r = zapusk(mir, '3', str(mir['v']))
        assert r.returncode == 0, r.stdout + r.stderr                                  # общий замок sprosit-astra.sh направлению не указ
    finally:
        obsh.close()


def test_potolok_deneg_ostanavlivaet_do_vyzova(mir):
    (mir['d'] / 'potolok').write_text('1')
    r = zapusk(mir, '1', str(mir['v']))
    assert r.returncode == 1 and 'СТОП' in r.stdout
    assert not (mir['d'] / 'vyzovy.txt').exists() and not (mir['d'] / 'sessii' / 'napr1.id').exists()


def test_proba_nichego_ne_zovet_i_ne_pishet(mir):
    r = zapusk(mir, '--proba', '2', str(mir['v']))
    assert r.returncode == 0, r.stdout + r.stderr
    o = r.stdout
    assert 'сессия napr2' in o and 'контекст БУДЕТ вставлен' in o and '.zamok-napr2' in o and 'свободен' in o
    assert not (mir['d'] / 'vyzovy.txt').exists() and not (mir['d'] / 'rashod.txt').exists()
    assert not (mir['d'] / 'sessii').exists() and not mir['papki'].exists()
    zapusk(mir, '2', str(mir['v']))
    o2 = zapusk(mir, '--proba', '2', str(mir['v'])).stdout
    assert 'контекст НЕ вставляется' in o2 and 'thread-napr2' in o2


def test_papka_po_umolchaniyu_i_plohoj_nomer(mir):
    assert zapusk(mir, '5', str(mir['v'])).returncode == 0
    papki = list((mir['papki'] / 'astra-napr5').iterdir())
    assert len(papki) == 1 and re.fullmatch(r'\d{4}-\d{6}-\d+', papki[0].name) and (papki[0] / 'otvet.md').is_file()
    for plohoj in ('8', '9', '10', '12', 'x'):                                         # сессий 8 и 9 нет: 0 — общая, 1..7 — направления
        r = zapusk(mir, plohoj, str(mir['v']))
        assert r.returncode == 1 and 'использование' in r.stderr
    assert zapusk(mir, '1', str(mir['tmp'] / 'net-takogo.md')).returncode == 1


def test_net_fajla_konteksta_sobiraetsya_iz_reestra(mir):
    assert not (mir['kont'] / 'kontekst-napr3.md').exists()
    r = zapusk(mir, '3', str(mir['v']))
    assert r.returncode == 0, r.stdout + r.stderr
    assert (mir['kont'] / 'kontekst-napr3.md').is_file()
    q = (mir['d'] / 'vopros-napr3.txt').read_text(encoding='utf-8')
    assert 'Направление 3' in q and 'Z30' in q and 'Z20' not in q and 'СКАЖИ-ЧТО-ВИДИШЬ' in q


def vopros_sessii(mir, n):
    return (mir['d'] / f'vopros-napr{n}.txt').read_text(encoding='utf-8').split('=====\n')[:-1]


def test_otkrytaya_sessiya_poluchaet_novyj_kontekst_odin_raz(mir):
    (mir['d'] / 'sessii').mkdir()
    (mir['d'] / 'sessii' / 'napr1.id').write_text('thread-staraya\n')                  # сессия создана ДО новой раскладки: отпечатка контекста у неё нет
    assert zapusk(mir, '1', str(mir['v'])).returncode == 0
    assert zapusk(mir, '1', str(mir['v'])).returncode == 0
    (mir['kont'] / 'kontekst-napr1.md').write_text('KONTEKST-NOVYJ-1\n', encoding='utf-8')  # файл контекста пересобрали
    r3 = zapusk(mir, '1', str(mir['v']))
    assert 'обновлён в открытой сессии' in r3.stdout
    q = vopros_sessii(mir, 1)
    assert 'ОБНОВЛЕНИЕ КОНТЕКСТА' in q[0] and 'KONTEKST-NAPRAVLENIYA-1' in q[0] and q[0].index('ОБНОВЛЕНИЕ') < q[0].index('СКАЖИ-ЧТО-ВИДИШЬ')
    assert 'KONTEKST' not in q[1] and 'ОБНОВЛЕНИЕ' not in q[1]                         # тот же контекст второй раз не шлём
    assert 'KONTEKST-NOVYJ-1' in q[2] and 'ОБНОВЛЕНИЕ' in q[2]                          # изменился — снова целиком
    assert (mir['d'] / 'vyzovy.txt').read_text().split().count('napr1') == 3          # во всех случаях — та же сессия (resume), не новая


def test_proba_pokazyvaet_obnovlenie_i_nichego_ne_pishet(mir):
    (mir['d'] / 'sessii').mkdir()
    (mir['d'] / 'sessii' / 'napr1.id').write_text('thread-staraya\n')
    o = zapusk(mir, '--proba', '1', str(mir['v'])).stdout
    assert 'будет ОБНОВЛЁН' in o and 'резерв денег: номер napr1-' in o
    assert not (mir['d'] / 'sessii' / 'napr1.kontekst-sha').exists() and not (mir['d'] / 'rashod.txt').exists()


def test_rezerv_deneg_pod_svoim_nomerom_i_zakryvaetsya_tem_zhe(mir):
    assert zapusk(mir, '1', str(mir['v'])).returncode == 0
    assert zapusk(mir, '2', str(mir['v'])).returncode == 0
    pered = [x.split() for x in (mir['d'] / 'rashod.txt').read_text().splitlines() if x.startswith('pered')]
    posle = [x.split() for x in (mir['d'] / 'rashod.txt').read_text().splitlines() if x.startswith('posle')]
    assert len(pered) == 2 and len(posle) == 2
    assert pered[0][1].startswith('napr1-') and pered[1][1].startswith('napr2-') and pered[0][1] != pered[1][1]
    assert [p[2:] for p in pered] == [p[2:] for p in pered] and all(len(p) == 4 and p[2].isdigit() and p[3].isdigit() for p in pered)   # вход и выход оценены числами
    assert posle[0][-1] == pered[0][1] and posle[1][-1] == pered[1][1]                  # закрывается ровно тот резерв, что открыт


def test_dva_voprosa_odnogo_napravleniya_v_raznye_papki(mir):
    assert zapusk(mir, '1', str(mir['v'])).returncode == 0
    assert zapusk(mir, '1', str(mir['v'])).returncode == 0
    papki = list((mir['papki'] / 'astra-napr1').iterdir())
    assert len(papki) == 2 and all((p / 'otvet.md').is_file() for p in papki)          # ответ второго не затёр первый


def test_kontekst_tolko_svoi_zadachi_i_slova():
    t = K.sobrat(2, ZADACHI, SHAPKA, SLOVA)
    zad = t.split('## Задачи')[1].split('## Слова')[0]
    sl = t.split('## Слова')[1]
    assert 'покраска моделей' in t.splitlines()[0]
    assert 'Z20' in zad and 'Z21' in zad                                                  # открытая и закрытая задачи направления 2
    assert 'Z10' not in zad and 'Z30' not in zad and 'чужой ЛК' not in zad                # чужие направления не попали
    assert 'про покраску' in sl and 'про закрытое' in sl                                  # Z21-n2 — задача направления 2
    assert 'про директора' not in sl and 'про ЛК' not in sl
    assert '🟢' in t and '🔴' in t and 'ТОЛЬКО это направление' in t


def test_kontekst_beret_iz_kartochki_tolko_nuzhnye_razdely():
    kart = ('# карточка\n## ❗ Требует внимания\n❗ Z20 — без рабочего\n## Открытые задачи (1)\nКАРТОЧКА-ЗАДАЧА\n## Рабочие сейчас\nr3 — Z20\n'
            '## Ход: последние 10 строк hod\nСТРОКА-ХОДА\n## Решения и разрешения владельца (по TG)\nTG 7000 решение-владельца\n'
            '## Открытые ❓ направления (из реестра)\n❓ 261 — Z20 вопрос\n## Память менеджера\nпамять\n')
    t = K.sobrat(2, ZADACHI, SHAPKA, SLOVA, kart)
    assert 'Z20 — без рабочего' in t and 'r3 — Z20' in t and 'решение-владельца' in t and '❓ 261' in t
    assert 'СТРОКА-ХОДА' not in t and 'память\n' not in t and 'КАРТОЧКА-ЗАДАЧА' not in t
    assert t.index('## Из карточки') < t.index('## Слова владельца')                          # карточка раньше слов: обрезка слов её не заденет
    assert '## Из карточки' not in K.sobrat(2, ZADACHI, SHAPKA, SLOVA)


def test_kontekst_slova_bez_Z_po_klyuchevym_otdelno_i_pomecheny():
    slova = SLOVA + ('28.12 11:00\tTG 9 владелец\t«текстуру велюра не видно» без номера задачи\n'
                     '28.12 11:01\tTG 10 директор\tтекстура-директорская запись\n')
    t = K.sobrat(2, ZADACHI, SHAPKA, slova)
    zpz, _, vozm = t.partition('## Возможно по теме')
    assert 'текстуру велюра' in vozm and 'текстуру велюра' not in zpz                      # без Z — только в «возможно», не в основном списке
    assert 'директорская запись' not in t                                                  # запись не от владельца не берётся
    assert 'текстуру велюра' not in K.sobrat(3, ZADACHI, SHAPKA, slova)                    # чужое направление её не получает


def test_kontekst_nomer_ne_iz_shapki_i_pustoe_napravlenie():
    with pytest.raises(ValueError):
        K.sobrat(9, ZADACHI, SHAPKA, SLOVA)
    t = K.sobrat(4, ZADACHI, SHAPKA, '')
    assert 'Задач в реестре у направления пока нет' in t and 'не найдено' in t


def test_kontekst_obrezka_po_razmeru(monkeypatch):
    slova = ''.join(f'28.12 10:{i:02d}\tTG {i}\t«слово {i}» Z20 ' + 'я' * 380 + '\n' for i in range(60))
    t = K.sobrat(2, ZADACHI, SHAPKA, slova)
    assert len(t.encode('utf-8')) <= K.MAKS_BAJT + 600
    assert 'слово 59' in t and 'слово 0»' not in t                                        # старые — первыми
