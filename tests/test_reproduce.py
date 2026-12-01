import gzip
import json
from pathlib import Path

from scripts.reproduce import REPORT, compare, write_outputs


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, ensure_ascii=False) + '\n'
    if path.suffix == '.gz':
        path.write_bytes(gzip.compress(text.encode('utf-8')))
    else:
        path.write_text(text, encoding='utf-8')


def test_compare_identical_and_equivalent_with_volatile(tmp_path):
    root = tmp_path / 'repo'
    work = tmp_path / 'work'

    same = Path('docs/same.json')
    _write_json(root / same, {'a': 1, 'b': 2})
    _write_json(work / same, {'a': 1, 'b': 2})
    res_same = compare(same, work / same, root=root, volatile_map={})
    assert res_same['comparison'] == 'identical'
    assert res_same['sha256_content'] == 'file'

    vol = Path('data/public/addresses.json.gz')
    _write_json(root / vol, {'meta': {'build_date': '2026-11-30', 'rows': 10}, 'streets': {}})
    _write_json(work / vol, {'meta': {'build_date': '2026-12-01', 'rows': 10}, 'streets': {}})
    res_vol = compare(vol, work / vol, root=root, volatile_map={vol: ('meta.build_date',)})
    assert res_vol['comparison'] == 'equivalent'
    assert res_vol['sha256_content'] == 'json_without_volatile_keys'
    assert res_vol['volatile_keys'] == ['meta.build_date']


def test_compare_different_and_missing_reference(tmp_path):
    root = tmp_path / 'repo'
    work = tmp_path / 'work'

    changed = Path('docs/changed.json')
    _write_json(root / changed, {'a': 1})
    _write_json(work / changed, {'a': 2, 'extra': None})
    res_changed = compare(changed, work / changed, root=root, volatile_map={})
    assert res_changed['comparison'] == 'different'
    assert res_changed['difference']['changed_keys'] == ['a', 'extra']

    missing = Path('docs/new-output.json')
    _write_json(work / missing, {'sites': 2})
    res_missing = compare(missing, work / missing, root=root, volatile_map={})
    assert res_missing['comparison'] == 'different'
    assert res_missing['difference'] == {'reference': 'missing'}


def test_write_outputs_only_writes_different_and_missing(tmp_path):
    root = tmp_path / 'repo'
    work = tmp_path / 'work'

    p_same = Path('docs/same.json')
    p_equiv = Path('data/public/addresses.json.gz')
    p_diff = Path('docs/diff.json')
    p_new = Path('docs/new.json')

    _write_json(root / p_same, {'v': 1})
    _write_json(work / p_same, {'v': 1})

    _write_json(root / p_equiv, {'meta': {'build_date': '2026-11-30'}, 'x': 1})
    _write_json(work / p_equiv, {'meta': {'build_date': '2026-12-01'}, 'x': 1})

    _write_json(root / p_diff, {'v': 1})
    _write_json(work / p_diff, {'v': 2})

    _write_json(work / p_new, {'sites': 2})

    vol_map = {p_equiv: ('meta.build_date',)}
    entries = [
        {
            'name': 'step1',
            'status': 'completed',
            'outputs': [
                compare(p_same, work / p_same, root=root, volatile_map=vol_map),
                compare(p_equiv, work / p_equiv, root=root, volatile_map=vol_map),
                compare(p_diff, work / p_diff, root=root, volatile_map=vol_map),
                compare(p_new, work / p_new, root=root, volatile_map=vol_map),
            ],
        }
    ]
    produced = {p: work / p for p in (p_same, p_equiv, p_diff, p_new)}
    report_path = work / REPORT
    _write_json(report_path, {'steps': entries})

    written = write_outputs(entries, produced, report_path, root=root)
    assert written == [p_diff, p_new, REPORT]

    # Equivalent file must NOT be overwritten (retains old volatile build_date)
    equiv_data = json.loads(gzip.decompress((root / p_equiv).read_bytes()))
    assert equiv_data['meta']['build_date'] == '2026-11-30'
    # Different and missing files were written
    assert json.loads((root / p_diff).read_text(encoding='utf-8')) == {'v': 2}
    assert json.loads((root / p_new).read_text(encoding='utf-8')) == {'sites': 2}
    assert (root / REPORT).is_file()


def test_write_outputs_refuses_when_any_step_failed(tmp_path):
    root = tmp_path / 'repo'
    work = tmp_path / 'work'

    p_diff = Path('docs/diff.json')
    _write_json(root / p_diff, {'v': 1})
    _write_json(work / p_diff, {'v': 2})

    entries = [
        {
            'name': 'ok_step',
            'status': 'completed',
            'outputs': [compare(p_diff, work / p_diff, root=root, volatile_map={})],
        },
        {'name': 'bad_step', 'status': 'failed'},
    ]
    report_path = work / REPORT
    _write_json(report_path, {'steps': entries})

    written = write_outputs(entries, {p_diff: work / p_diff}, report_path, root=root)
    assert written == []
    assert json.loads((root / p_diff).read_text(encoding='utf-8')) == {'v': 1}
    assert not (root / REPORT).exists()
