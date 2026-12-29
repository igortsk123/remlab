"""Z180-n16 (доп. к test_napr_napomni.py, r14): то, что мутанты основного файла не ловили — журнал не читается / нет журнала,
директору дошло только одним из двух путей, сбой ведущему не повторяет директору, битые строки журнала и записи входа не валят обход."""
import json
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(__file__))
from test_napr_napomni import direktoru, hod, napomni, slovo, vstavki, _put  # noqa: E402,F401
from test_napr_vklyuchenie import CHAT, mir, vhod, zapis, zapusti  # noqa: E402,F401  — mir: фикстура pytest


def zhurnal(mir):
    return mir['tmp'] / '4-perepiska.jsonl'


def test_zhurnal_ne_chitaetsya_ne_napominaem(mir):
    slovo(mir, '801', 3)
    zhurnal(mir).unlink(missing_ok=True)
    zhurnal(mir).mkdir()                                                     # вместо файла — папка: OSError ≠ «нет журнала»; неизвестно → молчим
    n0 = len(vstavki(mir))
    r = napomni(mir)
    assert r.returncode == 0, r.stderr
    assert len(vstavki(mir)) == n0 and direktoru(mir) == '' and 'napomneno_ved' not in zapis(mir, '801')


def test_net_zhurnala_voobshche_napominaem(mir):
    slovo(mir, '802', 3)
    zhurnal(mir).unlink(missing_ok=True)                                     # журнала нет совсем — ведущий ещё ни разу не отвечал
    n0 = len(vstavki(mir))
    assert napomni(mir).returncode == 0
    assert len(vstavki(mir)) == n0 + 1


def test_direktoru_doshlo_tolko_okno_ili_tolko_hod_metka_stoit(mir):
    slovo(mir, '803', 3)
    assert napomni(mir, NAPR_DIREKTORU_KOM='exit 1').returncode == 0         # окно директора не достали, строка в ХОД ушла
    assert zapis(mir, '803').get('napomneno_dir') and hod(mir).count('слово владельца 803') == 1
    slovo(mir, '804', 3)
    assert napomni(mir, NAPR_HOD='/nonexistent-dir/hod.txt').returncode == 0  # ХОД не записан, окно директора получило строку
    assert zapis(mir, '804').get('napomneno_dir') and direktoru(mir).count('сообщение 804') == 1


def test_ved_ne_doshlo_direktoru_ushlo_vtoroj_obhod_direktoru_ne_povtoryaet(mir):
    slovo(mir, '805', 3)
    (mir['tmp'] / 'sessii.tsv').write_text('3\tcommon\tmenedzher-3\n4\tcommon\twork:remlab-c1\n7\tcommon\tmenedzher-7\n', encoding='utf-8')   # окна ведущего нет → код 16
    assert napomni(mir).returncode == 0
    z = zapis(mir, '805')
    assert not z.get('napomneno_ved') and z.get('napomneno_dir') and direktoru(mir).count('сообщение 805') == 1
    n0 = len(vstavki(mir))                                                   # файл вставки пишется до отправки, при сбое он уже лежит
    (mir['tmp'] / 'sessii.tsv').write_text('3\tcommon\tmenedzher-3\n4\tcommon\tcommon:remlab-c1\n7\tcommon\tmenedzher-7\n', encoding='utf-8')
    assert napomni(mir).returncode == 0
    z = zapis(mir, '805')
    assert z.get('napomneno_ved') and len(vstavki(mir)) == n0 + 1
    assert direktoru(mir).count('сообщение 805') == 1 and hod(mir).count('слово владельца 805') == 1


def test_bitye_stroki_zhurnala_ne_valyat_obhod(mir):
    slovo(mir, '806', 3)
    with open(zhurnal(mir), 'a', encoding='utf-8') as f:
        f.write('\n5\nnull\n[1, 2]\n"строка"\n{оборванная\n' + json.dumps({'kuda': 'vladelec', 'itog': 'dostavleno'}) + '\n')   # без «t» — ответом не считается
    n0 = len(vstavki(mir))
    r = napomni(mir)
    assert r.returncode == 0 and 'Traceback' not in r.stderr, r.stderr
    assert len(vstavki(mir)) == n0 + 1


def test_bitaya_zapis_vhoda_ne_meshaet_ostalnym(mir):
    papka = mir['tmp'] / 'st' / 'vhod-vladelca'
    slovo(mir, '807', 3)
    staroe = (datetime.now(timezone.utc) - timedelta(hours=3)).strftime('%Y-%m-%dT%H:%M:%SZ')
    (papka / f'{CHAT}_000.json').write_text(json.dumps({'vremya': staroe, 'chat': CHAT, 'msg': '000'}), encoding='utf-8')   # нет «n»
    (papka / f'{CHAT}_001.json').write_text('[1, 2]', encoding='utf-8')                                                 # не объект
    (papka / f'{CHAT}_002.json').write_text('{оборвано', encoding='utf-8')                                              # не json
    (papka / f'{CHAT}_003.json').write_text(json.dumps({'vremya': staroe, 'n': '4', 'msg': '003'}), encoding='utf-8')   # нет «chat»
    n0 = len(vstavki(mir))
    r = napomni(mir)
    assert r.returncode == 0 and 'Traceback' not in r.stderr, r.stderr
    assert len(vstavki(mir)) >= n0 + 1 and zapis(mir, '807').get('napomneno_ved')
