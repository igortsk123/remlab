"""Z76-n30 (директор 27.12): сводка AD2 писала «Работников: 2 (router — 2)», а рабочих 11 — algor work:remlab-a1…a7, router рабочие:r12/r13,
pakardev rabochie. Код в main видит все машины с Z166 этап 1 (81238fded: окна remlab-<буква><номер> в любой сессии), но боевая копия
~/remlab-wt/ad2-boevaya в 12:54 откатана на 8749ba6d9 — до этой правки. Здесь — сквозная сборка состава с ТРЁХ машин сразу (algor, router,
pakardev + пустая common): поддельные tmux и ps у каждой машины, ssh-вызовы okna_rabochih разведены по машинам → таблица workers → строка
«Работников: 11» выпуска. Мутанты (на копии дерева): сессия work снова не смотрится, машина выпала из MASHINY, «rabochie» выпала из SESSII,
сумма по машинам — не сумма; все красные."""
import os
import stat
import subprocess
import sys

sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_dostavka import aktivnaya, at  # noqa: E402  (remlab_tmp.use, путь к ad2)
import dostavka as dv  # noqa: E402
import nablyudeniya as nab  # noqa: E402  (кладёт tools/direktor в путь — kto оттуда)
import kto  # noqa: E402,I001

V_HODE = 'работаю… (esc to interrupt)\n  Opus 5.5 · контекст 41%\n'
ZHDYOT = '❯ \n  Sonnet 5.5 · 5ч 20% · контекст 12%\n'
PUSTO = '❯ \n  Sonnet 5.5 · 5ч – · контекст 0%\n'

# Машины, как они стояли 27.12 вечером: (сессия, имя окна, живой claude в окне, низ окна)
MASHINY = {
    'algor': [('work', 'claude', True, ZHDYOT),                    # другой проект в общей сессии — не рабочий
              ('work', 'mc', False, ''),
              *[('work', f'remlab-a{n}', True, V_HODE if n % 2 else ZHDYOT) for n in range(1, 8)],
              ('work', 'remlab-d1', True, PUSTO),                   # очищенное окно (контекст 0 %) — задачи нет
              ('work', 'menedzher-2', True, ZHDYOT),                # менеджер — не рабочий
              ('tg-remlab', 'claude', True, ZHDYOT)],               # ведущий машины
    'router': [('рабочие', 'r3', False, ZHDYOT),                    # окно без claude — не считается
               ('рабочие', 'r12', True, V_HODE),
               ('рабочие', 'sovetnik-remlab', True, ZHDYOT),
               ('рабочие', 'r13', True, ZHDYOT),
               ('common', 'tg-remlab', True, ZHDYOT)],
    'pakardev': [('rabochie', 'c3', True, V_HODE),
                 ('rabochie', 'rab2', True, ZHDYOT),
                 ('pakardev', 'tg-remlab', True, ZHDYOT)],
    'common': [('common', 'tg-remlab', True, ZHDYOT)],
}
OZHIDAEM = {'algor': [f'рабочий remlab-a{n}' for n in range(1, 8)], 'common': [], 'pakardev': ['рабочий c3', 'рабочий rab2'],
            'router': ['рабочий r12', 'рабочий r13']}


def mashina_bin(papka, okna):
    """Поддельные tmux и ps одной машины: list-windows -a → «сессия|индекс|имя|pid», capture-pane -t S:i → низ окна, ps --ppid → claude у живых."""
    papka.mkdir(parents=True)
    stroki, zhivye = [], []
    for i, (ses, imya, zhiv, nizu) in enumerate(okna):
        pid = 2000 + i
        stroki.append(f'{ses}|{i}|{imya}|{pid}\n')
        (papka / f'{ses}:{i}.txt').write_text(nizu, encoding='utf-8')
        if zhiv:
            zhivye.append(str(pid))
    (papka / 'spisok.txt').write_text(''.join(stroki), encoding='utf-8')
    b = papka / 'bin'
    b.mkdir()
    (b / 'tmux').write_text('#!/bin/sh\ncase "$1" in\n  list-windows) cat "%s/spisok.txt" ;;\n  capture-pane) cat "%s/$4.txt" 2>/dev/null ;;\nesac\n'
                            % (papka, papka), encoding='utf-8')
    (b / 'ps').write_text('#!/bin/sh\n[ "$3" = -p ] && { echo bash; exit 0; }\ncase " %s " in *" $4 "*) echo claude ;; esac\n' % ' '.join(zhivye),
                          encoding='utf-8')
    for f in ('tmux', 'ps'):
        (b / f).chmod((b / f).stat().st_mode | stat.S_IXUSR)
    return b


def podmena_ssh(tmp_path, mashiny, molchit=()):
    """run для okna_rabochih: ssh <адрес машины> OKNA → тот же OKNA через sh с поддельными tmux/ps этой машины; без ssh — pakardev (своя).
    molchit — машины, у которых ssh отвечает 255 (машина недоступна)."""
    po_adresu = {m.ssh: imya for imya, m in kto.MASHINY.items()}
    bins = {imya: mashina_bin(tmp_path / imya, okna) for imya, okna in mashiny.items()}
    vyzovy = []

    def run(argv, **kw):
        imya = po_adresu[argv[-2]] if argv[0] == 'ssh' else None
        if imya is None:
            assert argv[:2] == ['sh', '-c']
            imya = next(k for k, m in kto.MASHINY.items() if m.ssh is None)
        vyzovy.append(imya)
        if imya in molchit:
            return subprocess.CompletedProcess(argv, 255, '', 'ssh: connect to host: timed out')
        env = dict(os.environ, PATH=f'{bins[imya]}:{os.environ["PATH"]}')
        return subprocess.run(['sh', '-c', argv[-1]], env=env, **kw)
    return run, vyzovy


def test_sostav_rabochih_s_treh_mashin(tmp_path, monkeypatch):
    """algor 7 (окна remlab-aN сессии work), router 2 (r12, r13), pakardev 2 (c3, rab2), common 0 — каждая машина опрошена ровно раз."""
    monkeypatch.delenv('AD2_BEZ_SETI', raising=False)
    run, vyzovy = podmena_ssh(tmp_path, MASHINY)
    okna = nab.okna_rabochih(run=run)
    assert okna == OZHIDAEM
    assert sorted(vyzovy) == sorted(kto.MASHINY)


def test_rabotnikov_11_v_vypuske(tmp_path, monkeypatch):
    """Тот же состав через таблицу workers в выпуск: «Работников: 11» и по строке на машину с рабочими (common с нулём строки не даёт)."""
    monkeypatch.delenv('AD2_BEZ_SETI', raising=False)
    run, _ = podmena_ssh(tmp_path, MASHINY)
    okna = nab.okna_rabochih(run=run)
    monkeypatch.setenv('AD2_BEZ_SETI', '1')
    akt, dom = aktivnaya(tmp_path)
    r = dv.vydat(akt, 'dir-A', at('09:02'), tmp_path / 'vyp', okna=okna, koren=dom)
    t = open(r['fayl'], encoding='utf-8').read().replace('\\', '')
    assert 'Работников: 11' in t, t
    for stroka in ('👷 algor — 7', '👷 router — 2', '👷 pakardev — 2'):
        assert stroka in t, (stroka, t)
    assert '👷 common' not in t and 'Работников: 2 ' not in t


def test_mashina_molchit_ostalnye_schitayutsya(tmp_path, monkeypatch):
    """router не ответил по ssh: его «?» (None), algor и pakardev считаются, в выпуске — «по router — нет свежих данных», а не «2»."""
    monkeypatch.delenv('AD2_BEZ_SETI', raising=False)
    run, _ = podmena_ssh(tmp_path, MASHINY, molchit=('router',))
    okna = nab.okna_rabochih(run=run)
    assert okna == {**OZHIDAEM, 'router': None}
    monkeypatch.setenv('AD2_BEZ_SETI', '1')
    akt, dom = aktivnaya(tmp_path)
    r = dv.vydat(akt, 'dir-A', at('09:02'), tmp_path / 'vyp', okna=okna, koren=dom)
    t = open(r['fayl'], encoding='utf-8').read().replace('\\', '')
    assert 'Работников: 9' in t and 'по router — нет свежих данных' in t, t
