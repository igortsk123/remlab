"""Z203 ч.9 (Z212 №1 + Z251 П1–П3): `mesh_audit_sync` — ключ ревизии из строки поколения, переделка Hunyuan только для Hunyuan,
«текущее» на экране владельца — своего конвейера. Без сети и базы (`db` подменяется)."""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, '..', 'salad'), os.path.join(HERE, '..')]
import mesh_audit_sync as S  # noqa: E402

SKU = '93965:3620374419694125847'


def run_decision(monkeypatch, tmp_path, row, verdict='redo'):
    """apply_decision с подставной базой; row — строка поколения. → (sql одной транзакцией, журнал)."""
    log, jr = [], []

    def fake_db(sql):
        log.append(sql)
        if sql.startswith('select path, source_sha'):
            return [[str(tmp_path)] + row]
        return []
    monkeypatch.setattr(S, 'db', fake_db)
    monkeypatch.setattr(S, 'journal', lambda *a, **k: jr.append(a))
    S.apply_decision({'generationKey': 'GK', 'sku': SKU, 'verdict': verdict, 'id': 7, 'manualAttemptNo': 1, 'comment': None})
    return log[-1], jr


def test_hunyuan_v1_kak_do_pravki(monkeypatch, tmp_path):
    sql, jr = run_decision(monkeypatch, tmp_path, ['sha16', 'v1'])
    assert f"revision_key='{SKU}|sha16|v1'" in sql
    assert ("insert into mesh_rework_requests (prod_decision_id, sku, source_sha, pipeline_version, rejected_generation_key, "
            f"manual_attempt_no) values (7, '{SKU}', 'sha16', 'v1', 'GK', 1) on conflict (prod_decision_id) do nothing;") in sql
    assert jr[0][2] == 'решение 7'                       # журнал Hunyuan — слово в слово прежний


def test_stroka_bez_versii_kak_ranshe_v1(monkeypatch, tmp_path):
    sql, _ = run_decision(monkeypatch, tmp_path, ['sha16'])          # старая форма ответа (2 колонки)
    assert f"revision_key='{SKU}|sha16|v1'" in sql and 'insert into mesh_rework_requests' in sql
    sql2, _ = run_decision(monkeypatch, tmp_path, ['sha16', ''])     # пустая версия
    assert f"revision_key='{SKU}|sha16|v1'" in sql2


def test_k1_svoj_klyuch_i_bez_zayavki_na_hunyuan(monkeypatch, tmp_path):
    sql, jr = run_decision(monkeypatch, tmp_path, ['sha16', 'k1v1'])
    assert f"revision_key='{SKU}|sha16|k1v1'" in sql and '|v1' not in sql
    assert 'insert into mesh_rework_requests' not in sql             # платной переделки Hunyuan по к1 нет
    assert "update asset_revisions set status='owner_reject'" in sql
    assert "update products set mesh_uri=null" in sql                # остальное — как было
    assert 'заявка на переделку Hunyuan не поставлена' in jr[0][2]
    assert os.path.exists(os.path.join(str(tmp_path), 'owner_reject.json'))


def test_k1_replace_needed_tozhe_svoj_klyuch(monkeypatch, tmp_path):
    sql, jr = run_decision(monkeypatch, tmp_path, ['sha16', 'k1v1'], verdict='replace_needed')
    assert f"revision_key='{SKU}|sha16|k1v1'" in sql and "status='replace_needed'" in sql
    assert jr[0][2] == 'решение 7'                                   # не «redo» — заявки и не было


def test_current_items_tolko_svoego_konvejera(monkeypatch):
    seen = []

    def fake_db(sql):
        seen.append(sql)
        return [[SKU, 'GK_H', 'sha16', '42', '2026-12-01T00:00:00Z', '1', '2026-12-01T00:00:00Z', 'шкаф', 'Шкаф', 'http://x/y.jpg',
                 'fresh', '', '']]
    monkeypatch.setattr(S, 'db', fake_db)
    monkeypatch.setattr(S, 'PIPELINE_VERSION', 'v1')
    items = S.current_items()
    sql = seen[0]
    assert "where g.pipeline_version = 'v1'" in sql and "where pipeline_version = 'v1' group by sku" in sql
    assert [i['generationKey'] for i in items] == ['GK_H'] and items[0]['revisionKey'] == f'{SKU}|sha16|v1'
