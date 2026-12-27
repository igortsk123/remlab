"""Z110 д1 (дефекты первого живого обхода 22.12): (1) «❓ 232\\. текст — советую …» — экранированная точка = номер, косые перед знаками markdownv2 снимаются до экранирования,
вопрос с числом-разделителем в начале текста не получает номер молча; (2) «Работников: N» — по факту окон сессии «рабочие», а не по имени окна."""
import os
import stat
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_dostavka import aktivnaya, at  # noqa: E402  (remlab_tmp.use, AD2_BEZ_SETI, путь к ad2)
from test_ad2_z110_voprosy import sobytiya  # noqa: E402
import dostavka as dv  # noqa: E402
import nablyudeniya as nab  # noqa: E402
import voprosy as vp  # noqa: E402


def vyd2(akt, dom, tmp_path, hhmm, okna, **kw):
    return dv.vydat(akt, 'dir-A', at(hhmm), tmp_path / 'vyp', okna=okna, koren=dom, **kw)


OKNA0 = {'algor': [], 'pakardev': ['рабочий p1']}


def syroj(r):
    return open(r['fayl'], encoding='utf-8').read()


# ---------- п. 1 (а): экранированная точка — номер ----------
@pytest.mark.parametrize('kosye', ['\\', '\\\\', '\\\\\\'])
def test_nomer_s_ekranirovannoj_tochkoj(kosye):
    assert vp.razobrat(f'❓ 232{kosye}. красить дальше? — советую да') == (232, 'красить дальше?', 'да')


def test_vyhod_s_ekranirovannym_nomerom_ne_daet_nomer_1(tmp_path):
    akt, dom = aktivnaya(tmp_path)
    r = vyd2(akt, dom, tmp_path, '09:02', OKNA0, voprosy=['❓ 232\\. красить дальше? — советую да'])
    sv_ = [x for x in syroj(r).splitlines() if x.startswith('❓')]
    assert sv_ == ['❓ 232 · красить дальше? — советую да'], sv_
    assert [subj for subj, _ in sobytiya(akt)] == ['vopros-232']
    assert not any('присвоен номер' in x for x in r['direktoru'])


# ---------- п. 1 (б): число и разделитель в начале текста — не новый номер, а строка директору ----------
def test_pohozhe_na_nomer_ne_beryotsya_v_vypusk(tmp_path):
    akt, dom = aktivnaya(tmp_path)
    r = vyd2(akt, dom, tmp_path, '09:02', OKNA0, voprosy=['❓ 232) красить дальше? — советую да', '❓ 5 · другой вопрос — советую нет'])
    t = syroj(r)
    assert '232' not in ''.join(x for x in t.splitlines() if x.startswith('❓')) and '❓ 5 · другой вопрос — советую нет' in t
    assert any('похож на номер 232' in x and '❓ 232 · …' in x for x in r['direktoru']), r['direktoru']
    assert [subj for subj, _ in sobytiya(akt)] == ['vopros-5'] and not any('присвоен номер' in x for x in r['direktoru'])
    assert vp.pohozhe_na_nomer('232. текст') == 232 and vp.pohozhe_na_nomer('232 этажа') is None and vp.pohozhe_na_nomer('текст 232.') is None


# ---------- п. 1 (в): косые перед знаками markdownv2 в тексте и совете не удваиваются ----------
def test_kosye_v_tekste_ne_udvaivayutsya(tmp_path):
    assert vp.razobrat('❓ 7 · снять \\(старое\\) и новое? — советую «да»\\.') == (7, 'снять (старое) и новое?', '«да».')
    assert vp.snyat_kosye('a\\.b \\\\\\. c\\\\d буква\\ж') == 'a.b . c\\\\d буква\\ж'          # перед не-знаками (буква, конец) косая остаётся
    akt, dom = aktivnaya(tmp_path)
    r = vyd2(akt, dom, tmp_path, '09:02', OKNA0, voprosy=['❓ 7 · снять \\(старое\\) — советую «да»\\.', '❓ без номера \\(тут\\) — советую да'])
    stroki = [x for x in syroj(r).splitlines() if x.startswith('❓')]
    assert '❓ 7 · снять \\(старое\\) — советую «да»\\.' in stroki, stroki          # ровно одно экранирование
    assert not any('\\\\' in x for x in stroki), stroki
    assert 'тут' in ''.join(x for x in stroki), stroki


# ---------- п. 2: Работников — по факту окон ----------
def _fake_tmux(tmp_path, okna, bez_claude=()):
    """okna: [(индекс, имя, низ окна)] — поддельный tmux в PATH: list-windows и capture-pane; поддельный ps: у окон из bez_claude (индексы) дочернего claude нет (pid = 1000 + индекс)."""
    bin_ = tmp_path / 'bin'
    bin_.mkdir()
    for i, n, nizu in okna:
        (tmp_path / f'pane{i}.txt').write_text(nizu, encoding='utf-8')
    spisok = ''.join(f'рабочие|{i}|{n}|{1000 + i}\n' for i, n, _ in okna)          # Z166: OKNA спрашивает `list-windows -a` — сессия первым полем
    (tmp_path / 'spisok.txt').write_text(spisok, encoding='utf-8')
    skript = bin_ / 'tmux'
    skript.write_text('#!/bin/sh\ncase "$1" in\n  list-windows) cat "%s/spisok.txt" ;;\n  capture-pane) n=${4#*:}; cat "%s/pane$n.txt" ;;\nesac\n' % (tmp_path, tmp_path), encoding='utf-8')
    skript.chmod(skript.stat().st_mode | stat.S_IXUSR)
    ps = bin_ / 'ps'
    ps.write_text('#!/bin/sh\n[ "$3" = -p ] && { echo bash; exit; }\ncase " %s " in *" $4 "*) ;; *) echo claude;; esac\n' % ' '.join(str(1000 + i) for i in bez_claude), encoding='utf-8')     # ps -o comm= -p PID (shell) и --ppid PID (дети)
    ps.chmod(ps.stat().st_mode | stat.S_IXUSR)
    return bin_


PUSTO = '❯ \n  Sonnet 5.5 · 5ч – · 7д 13% · контекст 0%\n  ⏵⏵ auto mode on\n'
S_ZADACHEJ = '❯ \n  Opus 5.5 · 5ч – · 7д 30% · контекст 12%\n'
V_HODE = 'работаю… (esc to interrupt)\n  Opus 5.5 · контекст 0%\n'


def test_okna_po_faktu_a_ne_po_imeni(tmp_path):
    bin_ = _fake_tmux(tmp_path, [(0, 'рабочий 1', PUSTO), (1, 'рабочий 2', V_HODE), (2, 'r3', S_ZADACHEJ), (3, 'sovetnik-remlab', S_ZADACHEJ),
                                 (4, 'r4', PUSTO), (5, 'рабочий 5', '❯ \nбез статусбара\n'), (6, 'рабочий 6', S_ZADACHEJ)])
    env = {**os.environ, 'PATH': f'{bin_}:{os.environ["PATH"]}'}
    out = subprocess.run(['sh', '-c', nab.OKNA], capture_output=True, text=True, env=env).stdout.split('\n')
    # пустые очищенные (0, 4) и советник не считаются; r3 — окно с задачей и называется «рабочий r3»; «в ходе» считается, даже если контекст 0 %
    assert [w for w in out if w] == ['рабочий 2', 'рабочий r3', 'рабочий 5', 'рабочий 6']


def test_rabotnikov_v_vypuske_po_faktu_okon(tmp_path):
    akt, dom = aktivnaya(tmp_path)
    okna = {'algor': [], 'pakardev': [], 'common': ['рабочий 2', 'рабочий 3'], 'router': ['рабочий 2', 'рабочий r3', 'рабочий r4']}
    r = vyd2(akt, dom, tmp_path, '09:02', okna)
    t = syroj(r).replace('\\', '')
    assert 'Работников: 5' in t and '👷 common — 2' in t and '👷 router — 3' in t, t
