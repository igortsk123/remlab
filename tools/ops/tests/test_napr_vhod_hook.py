"""Z180-n13г: хук UserPromptSubmit napr-vhod-hook — слово владельца из темы группы (<channel … message_thread_id=…>) одной командой napr-vhod уходит ведущему;
General, личный чат, голос, вложения, код 3/17/сбой, несколько тегов, мусор на входе. Сам napr-vhod — подставной (пишет аргументы, возвращает заданный код)."""
import json
import os
import stat
import subprocess
import sys

import pytest

KOD = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'direktor', 'napravleniya')
HOOK = os.path.join(KOD, 'napr-vhod-hook')
STUB = '''#!/usr/bin/env python3
import json, os, sys
open(os.environ['STUB_LOG'], 'a').write(json.dumps(sys.argv[1:], ensure_ascii=False) + '\\n')
print('доставлено: 🚀 Выкладка №1')
sys.exit(int(os.environ.get('STUB_RC', '0')))
'''
CHAT = '-1005835219050'


def teg(thread='8', msg='501', tekst='покажи итоги', chat=CHAT, user='igor', **extra):
    at = f'source="telegram" chat_id="{chat}" message_id="{msg}" user="{user}" ts="2026-12-29T08:00:00Z"'
    if thread is not None:
        at += f' message_thread_id="{thread}"'
    for k, v in extra.items():
        at += f' {k}="{v}"'
    return f'<channel {at}>{tekst}</channel>'


@pytest.fixture()
def mir(tmp_path):
    stub = tmp_path / 'napr-vhod-stub'
    stub.write_text(STUB, encoding='utf-8')
    stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
    env = dict(os.environ, NAPR_VHOD_PUT=str(stub), STUB_LOG=str(tmp_path / 'stub.log'), NAPR_VHOD_HOOK_LOG=str(tmp_path / 'hook.log'), HOME=str(tmp_path))
    env.pop('NAPR_ACK_WAIT', None)
    return dict(env=env, tmp=tmp_path)


def zapustit(mir, prompt, syroj=None, **env):
    """prompt — текст промпта (оборачивается в JSON хука); syroj — отдать на стандартный ввод как есть (мусор)."""
    vhod = syroj if syroj is not None else json.dumps({'prompt': prompt}, ensure_ascii=False)
    return subprocess.run([sys.executable, '-I', HOOK], input=vhod, capture_output=True, text=True, env=dict(mir['env'], **env))


def vyzovy(mir):
    put = mir['tmp'] / 'stub.log'
    return [json.loads(ln) for ln in put.read_text(encoding='utf-8').splitlines()] if put.exists() else []


def test_tekst_iz_temy_uhodit_v_napr_vhod(mir):
    p = zapustit(mir, teg())
    assert p.returncode == 0, p.stderr
    (a,) = vyzovy(mir)
    assert a[a.index('--thread') + 1] == '8' and a[a.index('--msg') + 1] == '501' and a[a.index('--tekst') + 1] == 'покажи итоги'
    assert a[a.index('--ot') + 1] == 'igor' and a[a.index('--chat') + 1] == CHAT and '--queue' in a
    assert 'ПЕРЕДАНО ВЕДУЩЕМУ' in p.stdout and 'НЕ отвечай' in p.stdout


def test_general_i_lichnyj_chat_ne_trogaem(mir):
    p = zapustit(mir, teg(thread=None) + '\n' + teg(thread=None, chat='95903801'))
    assert p.returncode == 0 and p.stdout == '' and vyzovy(mir) == []


def test_kod_3_molchit_slovo_direktora(mir):
    p = zapustit(mir, teg(), STUB_RC='3')
    assert p.returncode == 0 and p.stdout == ''
    assert len(vyzovy(mir)) == 1


def test_kod_17_peredano_s_pometkoj(mir):
    p = zapustit(mir, teg(), STUB_RC='17')
    assert 'ПЕРЕДАНО ВЕДУЩЕМУ' in p.stdout and 'НЕ ПЕРЕДАНО' not in p.stdout and 'код 17' in p.stdout


def test_sboj_napr_vhod_govorit_ne_peredano(mir):
    p = zapustit(mir, teg(), STUB_RC='2')
    assert p.returncode == 0 and 'НЕ ПЕРЕДАНО' in p.stdout and 'код 2' in p.stdout


def test_net_programmy_napr_vhod_hook_ne_padaet(mir):
    p = zapustit(mir, teg(), NAPR_VHOD_PUT='/net/takogo/napr-vhod')
    assert p.returncode == 0 and 'НЕ ПЕРЕДАНО' in p.stdout


def test_foto_peredaetsya_sam_podpis_plagina_ne_tekst(mir):
    zapustit(mir, teg(tekst='(photo)', image_path='/tmp/inbox/f1.jpg'))
    (a,) = vyzovy(mir)
    assert a[a.index('--foto') + 1] == '/tmp/inbox/f1.jpg' and '--tekst' not in a


def test_foto_s_podpisyu_oba(mir):
    zapustit(mir, teg(tekst='вот диван', image_path='/tmp/inbox/f2.jpg'))
    (a,) = vyzovy(mir)
    assert a[a.index('--tekst') + 1] == 'вот диван' and a[a.index('--foto') + 1] == '/tmp/inbox/f2.jpg'


def test_golos_tolko_napominanie_ne_zvonit(mir):
    p = zapustit(mir, teg(tekst='(voice message)', attachment_kind='voice', attachment_file_id='AwACxyz'))
    assert vyzovy(mir) == [] and 'ГОЛОС' in p.stdout and 'AwACxyz' in p.stdout and '--golos' in p.stdout


def test_dokument_tolko_napominanie(mir):
    p = zapustit(mir, teg(tekst='(document: a.pdf)', attachment_kind='document', attachment_file_id='BQAC1', attachment_name='a.pdf'))
    assert vyzovy(mir) == [] and 'ВЛОЖЕНИЕ (document)' in p.stdout and 'BQAC1' in p.stdout


def test_dva_slova_v_odnom_prompte_dva_vyzova(mir):
    p = zapustit(mir, teg(thread='6', msg='601', tekst='раз') + '\n' + teg(thread='10', msg='602', tekst='два'))
    a = vyzovy(mir)
    assert [x[x.index('--thread') + 1] for x in a] == ['6', '10'] and p.stdout.count('ПЕРЕДАНО ВЕДУЩЕМУ') == 2


def test_pustoj_tekst_bez_foto_ne_zvonit(mir):
    zapustit(mir, teg(tekst='   '))
    assert vyzovy(mir) == []


def test_musor_na_vhode(mir):
    for vhod in ('не json', '{}', '{"prompt": null}', '{"prompt": "[обход директора день]"}', ''):
        p = zapustit(mir, None, syroj=vhod)
        assert p.returncode == 0 and p.stdout == ''
    assert vyzovy(mir) == []


def test_zhurnal_pishetsya_dazhe_kogda_slov_net(mir):
    zapustit(mir, 'просто текст без тегов')
    assert 'net-slov' in (mir['tmp'] / 'hook.log').read_text(encoding='utf-8')
    zapustit(mir, teg())
    assert 'thread=8' in (mir['tmp'] / 'hook.log').read_text(encoding='utf-8')


def test_ack_wait_po_umolchaniyu_15_s_ne_180(mir):
    mir['env']['STUB_LOG'] = str(mir['tmp'] / 'stub.log')
    stub2 = mir['tmp'] / 'napr-vhod-env'
    stub2.write_text('#!/usr/bin/env python3\nimport os\nopen(os.environ["STUB_LOG"], "a").write(os.environ.get("NAPR_ACK_WAIT", "нет") + "\\n")\n', encoding='utf-8')
    stub2.chmod(stub2.stat().st_mode | stat.S_IEXEC)
    zapustit(mir, teg(), NAPR_VHOD_PUT=str(stub2))
    assert (mir['tmp'] / 'stub.log').read_text(encoding='utf-8').strip() == '15'
    zapustit(mir, teg(), NAPR_VHOD_PUT=str(stub2), NAPR_ACK_WAIT='40')
    assert (mir['tmp'] / 'stub.log').read_text(encoding='utf-8').splitlines()[-1] == '40'


def test_general_ne_obryvaet_sleduyushchij_teg(mir):
    p = zapustit(mir, teg(thread=None, msg='700', tekst='общее') + '\n' + teg(thread='7', msg='701', tekst='в тему три'))
    (a,) = vyzovy(mir)
    assert a[a.index('--msg') + 1] == '701' and p.stdout.count('ПЕРЕДАНО ВЕДУЩЕМУ') == 1
