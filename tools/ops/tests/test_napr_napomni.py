"""Z180-n16 (цель 5 направления №1, владелец TG 759–760): слово владельца без ответа ведущего ≥ 2 ч → строка в окно ведущего и директору (раз на слово).
napr-napomni: ответ ведущего в тему берётся из журнала направления (kuda=vladelec, itog=dostavleno, не раньше слова). ssh, tmux, Telegram — подставные."""
import json
import os
import sys
from datetime import datetime, timedelta, timezone

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_napr_vklyuchenie import CHAT, mir, vhod, zapis, zapusti  # noqa: E402,F401  — mir: фикстура pytest


def _put(mir, msg):
    return mir['tmp'] / 'st' / 'vhod-vladelca' / f'{CHAT}_{msg}.json'


def sleduyushchij_k(mir):
    """№ следующего сообщения директору направлению №4: по журналу, как napr.nomer_soobscheniya."""
    k = 0
    try:
        for ln in open(mir['tmp'] / '4-perepiska.jsonl', encoding='utf-8'):
            if json.loads(ln).get('kto') == 'direktor':
                k += 1
    except OSError:
        pass
    return k + 1


def slovo(mir, msg, chasov_nazad, thread='8'):
    """Слово владельца в тему №4, принятое ведущим, «пришло» chasov_nazad часов назад."""
    zapusti(mir, 'napr-prinyal', '4', str(sleduyushchij_k(mir)))
    assert vhod(mir, '--tekst', f'сделай диван {msg}', thread=thread, msg=msg).returncode == 0
    z = zapis(mir, msg)
    z['vremya'] = (datetime.now(timezone.utc) - timedelta(hours=chasov_nazad)).strftime('%Y-%m-%dT%H:%M:%SZ')
    _put(mir, msg).write_text(json.dumps(z, ensure_ascii=False), encoding='utf-8')


def vstavki(mir):
    """Тексты напоминаний, ушедших ведущим (файл «-napomni» в папке вставок)."""
    return [p.read_text(encoding='utf-8') for p in sorted((mir['tmp'] / 'vhod').iterdir()) if p.name.endswith('-napomni.txt')]


def okruzhenie(mir):
    return dict(NAPR_DIREKTORU_KOM=f'cat >> {mir["tmp"]}/direktoru.log', NAPR_HOD=str(mir['tmp'] / 'hod.txt'))


def direktoru(mir):
    try:
        return (mir['tmp'] / 'direktoru.log').read_text(encoding='utf-8')
    except OSError:
        return ''


def hod(mir):
    try:
        return (mir['tmp'] / 'hod.txt').read_text(encoding='utf-8')
    except OSError:
        return ''


def napomni(mir, *args, **env):
    return zapusti(mir, 'napr-napomni', *args, **dict(okruzhenie(mir), **env))


def test_bez_otveta_tri_chasa_ved_i_direktoru_odin_raz(mir):
    slovo(mir, '701', 3)
    n0 = len(vstavki(mir))
    r = napomni(mir)
    assert r.returncode == 0, r.stderr
    novye = vstavki(mir)[n0:]
    assert len(novye) == 1 and 'без ответа' in novye[0] and '701' in novye[0] and 'сделай диван 701' in novye[0]
    assert 'без ответа' in direktoru(mir) and '701' in direktoru(mir)
    assert 'БЕЗ ОТВЕТА' in hod(mir) and '701' in hod(mir)
    z = zapis(mir, '701')
    assert z.get('napomneno_ved') and z.get('napomneno_dir')
    r2 = napomni(mir)                                                        # второй обход: то же слово второй раз не напоминаем
    assert '≥ 2 ч: 0' in r2.stdout
    assert len(vstavki(mir)) == n0 + 1 and direktoru(mir).count('сообщение 701') == 1 and hod(mir).count('слово владельца 701') == 1


def test_menshe_dvuh_chasov_ne_trogaem(mir):
    slovo(mir, '702', 1.5)
    n0 = len(vstavki(mir))
    assert napomni(mir).returncode == 0
    assert len(vstavki(mir)) == n0 and direktoru(mir) == '' and 'napomneno_ved' not in zapis(mir, '702')


def test_porog_chasov_parametrom(mir):
    slovo(mir, '703', 1.5)
    n0 = len(vstavki(mir))
    assert napomni(mir, '--chasov', '1').returncode == 0
    assert len(vstavki(mir)) == n0 + 1


def test_otvet_vedushchego_posle_slova_snimaet_napominanie(mir):
    slovo(mir, '704', 3)
    (mir['tmp'] / 'otvet.md').write_text('Готово, диван перекрашен.\n', encoding='utf-8')
    assert zapusti(mir, 'napr-otvet', '4', str(mir['tmp'] / 'otvet.md')).returncode == 0
    n0 = len(vstavki(mir))
    assert napomni(mir).returncode == 0
    assert len(vstavki(mir)) == n0 and direktoru(mir) == '' and hod(mir) == ''


def test_otvet_do_slova_ne_schitaetsya(mir):
    zhurnal = mir['tmp'] / '4-perepiska.jsonl'
    zhurnal.write_text(json.dumps({'kuda': 'vladelec', 'itog': 'dostavleno', 't': '2026-12-01T10:00:00Z'}) + '\n', encoding='utf-8')
    slovo(mir, '705', 3)
    n0 = len(vstavki(mir))
    assert napomni(mir).returncode == 0
    assert len(vstavki(mir)) == n0 + 1


def test_oshibochnyj_otvet_ne_snimaet(mir):
    slovo(mir, '706', 3)
    with open(mir['tmp'] / '4-perepiska.jsonl', 'a', encoding='utf-8') as f:
        f.write(json.dumps({'kuda': 'vladelec', 'itog': 'oshibka-1', 't': (datetime.now(timezone.utc)).strftime('%Y-%m-%dT%H:%M:%SZ')}) + '\n')
    n0 = len(vstavki(mir))
    assert napomni(mir).returncode == 0
    assert len(vstavki(mir)) == n0 + 1


def test_staroe_slovo_starshe_okna_ne_napominaem(mir):
    slovo(mir, '707', 60)
    n0 = len(vstavki(mir))
    assert napomni(mir).returncode == 0
    assert len(vstavki(mir)) == n0 and direktoru(mir) == ''


def test_proba_nichego_ne_otpravlyaet_i_ne_pomechaet(mir):
    slovo(mir, '708', 3)
    n0 = len(vstavki(mir))
    r = napomni(mir, '--proba')
    assert r.returncode == 0 and '708' in r.stdout
    assert len(vstavki(mir)) == n0 and direktoru(mir) == '' and hod(mir) == '' and 'napomneno_ved' not in zapis(mir, '708')


def test_direktoru_ne_doshlo_napominanie_ved_ne_teryaetsya(mir):
    slovo(mir, '709', 3)
    n0 = len(vstavki(mir))
    assert napomni(mir, NAPR_DIREKTORU_KOM='exit 1', NAPR_HOD='/nonexistent-dir/hod.txt').returncode == 0
    z = zapis(mir, '709')
    assert len(vstavki(mir)) == n0 + 1 and z.get('napomneno_ved') and not z.get('napomneno_dir')
    assert napomni(mir).returncode == 0                                      # следующий обход догоняет директора, ведущему второй раз не шлёт
    z = zapis(mir, '709')
    assert len(vstavki(mir)) == n0 + 1 and z.get('napomneno_dir') and direktoru(mir).count('сообщение 709') == 1


def test_nevernyj_vyzov(mir):
    assert napomni(mir, '--chto-to').returncode == 2
    assert napomni(mir, '--chasov', 'много').returncode == 2
