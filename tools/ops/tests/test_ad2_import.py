"""AD2 · импорт текущего среза директора в теневую базу (tools/direktor/ad2, T-20261217-ai-director-2 B; перенос stage03 комплекта).
Подставной срез: три задачи (одна с диапазоном TG), сводка с расхождением % и строкой без задачи, журнал msg/tekst/zakryt,
три дела блокнота. Проверяем то же, что verify_import комплекта (без потерь, повтор, откат битой строки, чужой срез), и статистику.
Настоящие файлы директора в репозиторий не кладутся. Запуск: `python -m pytest tools/ops/tests/test_ad2_import.py -q -p no:cacheprovider`."""
import json
import os
import sys

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'scout'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_ad2_import')
for _k in ('AD2_SBOI', 'AD2_RESHENIYA', 'AD2_VYKLADKA', 'AD2_SCHETCHIKI', 'AD2_SOSTAV'):  # живые журналы pakardev (и строка выкладки Z85) в тесты не подмешиваются
    os.environ[_k] = '/net-takoj-papki/' + _k
os.environ['AD2_TRANSPORT'] = '/net-takoj-papki/*.jsonl'   # ответы бота тесты подставляют сами, живые записи разговоров не читают
os.environ['AD2_BEZ_SETI'] = '1'                       # AD2 в тестах: ни Clore, ни ssh (все тесты AD2 импортируют этот модуль)
sys.path.insert(0, os.path.join(ROOT, 'tools', 'direktor', 'ad2'))
import import_tekushchee as imp  # noqa: E402
import verify_tekushchee as ver  # noqa: E402
from store import Conflict, tx  # noqa: E402

REESTR = ('# Реестр задач (подставной)\n'
          'Z1\tВ ночь — главное\tпокрасить сотню\t5\tр6\t6256,6257\t~/remlab-logs/T-20261216-k5-100/brif.md\n'
          'Z2\tПотом\tправка плана\t100\tв main abc\t5971–5976,6268\tT-20261217-pravka\n'
          'Z4\tПотом\tдиапазон без журнала\t0\tочередь\t100\t-\n')
SVODKA = ('*Обход 21:44 чт · открыто задач 2, готовность 2 %*\n'
          '⏳ 1\\. покрасить сотню — 7 % · ❗ стоит 5 ч\n'
          '✅ 2\\. правка плана — 100 %\n'
          '⏳ 3\\. строка без задачи — 50 %\n')
ZHURNAL = [
    {'t': 'msg', 'bot': 'tg-remlab', 'id': 6256, 'ts': '2026-12-17T10:00:00Z', 'chat': '1', 'user': 'u', 'tip': 'text', 'nachalo': 'a'},
    {'t': 'msg', 'bot': 'tg-remlab', 'id': 6257, 'ts': '2026-12-17T10:01:00Z', 'chat': '1', 'user': 'u', 'tip': 'voice', 'nachalo': 'b'},
    {'t': 'tekst', 'bot': 'tg-remlab', 'id': 6257, 'ts': '2026-12-17T10:02:00Z', 'nachalo': 'расшифровка'},
    {'t': 'msg', 'bot': 'tg-remlab', 'id': 7000, 'ts': '2026-12-17T10:03:00Z', 'chat': '1', 'user': 'u', 'tip': 'text', 'nachalo': 'c'},
    {'t': 'zakryt', 'bot': 'tg-remlab', 'id': 6256, 'ts': '2026-12-17T10:05:00Z', 'adres': 'план zadachi.tsv · Z1', 'kto': 'директор'},
]
BLOKNOT = ('# блокнот\n- 2026-12-10 21:13 — дело 1\n- 2026-12-11 17:12 — дело 2\n- 2026-12-15 01:51 — дело 3\n'
           '- 2026-12-16 09:00 — прочее\n')


def srez(d, bloknot=BLOKNOT):
    d.mkdir(exist_ok=True)
    teksty = {'glavnye-zadachi.txt': '# главные\n1 · правка плана (TG 6408) · Z2\n', 'zadachi.tsv': REESTR,
              'svodka-obhoda.md': SVODKA, 'journal.jsonl': ''.join(json.dumps(e, ensure_ascii=False) + '\n' for e in ZHURNAL),
              'plan-zadach.md': '# План\n**П1.261 · конвейеры** — 81 %\n', 'obhod-direktora-posl-300.log': '2026-12-17T21:08Z obhod · x\n',
              'session-scratch.md': bloknot}
    for k, v in teksty.items():
        (d / k).write_text(v, encoding='utf-8')
    return d


def test_kak_v_komplekte(tmp_path):
    out = ver.verify(srez(tmp_path / 'vhod'))
    assert out['lossless'] and out['replay'] == 'already_imported' and out['identical_dump']
    assert out['broken_input_rollback'] and out['mixed_snapshot_rejected']
    n = out['counts']
    assert (n['tasks'], n['reported_done'], n['refs'], n['matched_numeric']) == (3, 1, 10, 2)
    assert n['added_refs'] == [5971, 5972, 5973, 5974, 5975, 5976]
    assert n['conflicting_pct'] == {'Z1': [5, 7]}                 # оба утверждения сохранены, большее не выбрано
    assert n['unmapped_report'] == ['Z3']
    assert n['events'] == {'msg': 3, 'tekst': 1, 'zakryt': 1} and n['open_messages'] == 2
    assert n['unresolved_notes'] == 3 and n['unresolved_transcripts'] == 0 and n['T_candidates'] == 2


def test_sverka_lovit_poteryu(tmp_path):
    vhod = srez(tmp_path / 'vhod')
    db = tmp_path / 'ad2.sqlite'
    imp.import_folder(db, vhod)
    assert ver.sverka(db, vhod) == []
    (vhod / 'zadachi.tsv').write_text(REESTR.replace('\t5\tр6', '\t6\tр6') + 'Z9\tx\tновая\t1\tкто\t1\t-\n', encoding='utf-8')
    bad = ver.sverka(db, vhod)
    assert any('строк в реестре 4' in b for b in bad) and any('Z1: %' in b for b in bad)


def test_bloknot_drugoj_srez_otkaz(tmp_path):
    with pytest.raises(Conflict, match='notes differ'):
        imp.import_folder(tmp_path / 'ad2.sqlite', srez(tmp_path / 'vhod', bloknot='# пусто\n'))


def test_vtoroj_srez_v_tu_zhe_bazu(tmp_path):
    db = tmp_path / 'ad2.sqlite'
    imp.import_folder(db, srez(tmp_path / 'a'))
    b = srez(tmp_path / 'b')
    (b / 'svodka-obhoda.md').write_text(SVODKA + '⏳ 4\\. ещё — 1 %\n', encoding='utf-8')
    with pytest.raises(Conflict):
        imp.import_folder(db, b)


def test_dela_s_naznacheniem(tmp_path, monkeypatch):
    """18.12: ночной свод убрал три дела из блокнота с назначениями — импорт принимает и пишет назначения; без назначения — отказ."""
    import subprocess
    repo = tmp_path / "repo"
    (repo / ".memory_bank" / "plans").mkdir(parents=True)
    (repo / ".memory_bank" / "plans" / "pokaz-try-01.md").write_text("x", encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    monkeypatch.setenv("REMLAB_REPO", str(repo))
    vhod = srez(tmp_path / "vhod", bloknot="# блокнот чист\n")
    (vhod / "glavnye-zadachi.txt").write_text("1 · правка плана (TG 6408) · Z2\n- утро (из блокнота): (а) TG 5096 гейты; (б) OOMScoreAdjust 500\n", encoding="utf-8")
    db = tmp_path / "ad2.sqlite"
    st, res = imp.import_folder(db, vhod)
    assert res == "imported" and st["unresolved_notes"] == 0 and st["notes_assigned"] == ["10 21:13", "11 17:12", "15 01:51"]
    with tx(db, True) as c:
        assert c.execute("SELECT count(*) FROM legacy WHERE source=\"B-scratch\" AND ref=\"naznachenie\"").fetchone() == (3,)
    (vhod / "glavnye-zadachi.txt").write_text("1 · правка плана (TG 6408) · Z2\n", encoding="utf-8")
    with pytest.raises(Conflict, match="10 21:13"):
        imp.import_folder(tmp_path / "ad2-b.sqlite", vhod)
