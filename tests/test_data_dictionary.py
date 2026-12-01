import csv
import gzip
import json
import re
from contextlib import closing
from pathlib import Path

import pytest

from app.main import create_app

ROOT = Path(__file__).resolve().parents[1]
DICTIONARY = ROOT / 'docs/DATA_DICTIONARY.md'
OPTIONAL_PREFIX = '（選用）'
PUBLIC_NON_DATA = {
    'data/public/population/README.md': '資料說明與授權',
    'data/public/population/pipeline/README.md': '人口整備操作文件',
    'data/public/population/pipeline/audit.py': '人口整備程式',
    'data/public/population/pipeline/rerun.sh': '下載及整備腳本',
}
LEGACY_TABLES = {
    'allocations',
    'events',
    'experiments',
    'meta',
    'photos',
    'profile_history',
    'report_audit',
    'reports',
    'sessions',
    'shelter_audit',
    'shelters',
    'users',
}


def parse_dictionary(text):
    sections = {}
    section = fields = None
    for line in text.splitlines():
        if match := re.fullmatch(r'### `((?:data/public/|docs/|sqlite:)[^`]+)`', line):
            name = match[1]
            assert name not in sections, name
            section = sections[name] = {}
            fields = None
        elif line.startswith(('## ', '### ')):
            section = fields = None
        elif section is not None and (match := re.fullmatch(r'#### `([^`]+)`', line)):
            location = match[1]
            assert location not in section, location
            fields = section[location] = {}
        elif fields is not None and line.startswith('| `'):
            name, field_type, unit, description = [cell.strip() for cell in line.split('|')[1:-1]]
            name = name.strip('`')
            assert name not in fields, name
            optional = description.startswith(OPTIONAL_PREFIX)
            assert field_type and unit and description.removeprefix(OPTIONAL_PREFIX).strip(), line
            fields[name] = optional
    return sections


def dictionary_tables():
    return parse_dictionary(DICTIONARY.read_text(encoding='utf-8'))


def assert_fields_match(documented, actual, context=''):
    required = {name for name, optional in documented.items() if not optional}
    allowed = set(documented)
    missing = required - actual
    extra = actual - allowed
    assert not missing and not extra, (context, missing, extra)


def records_at(data, location):
    assert location == '$' or location.startswith('$/'), location
    records = [data]
    for token in location.split('/')[1:]:
        if token == '*':
            records = [
                record
                for group in records
                for record in (group.values() if isinstance(group, dict) else group)
            ]
        else:
            records = [record[token] for record in records if token in record]
    assert records, location
    return records


def record_fields(records):
    fields = set()
    for record in records:
        fields.update(record if isinstance(record, dict) else map(str, range(len(record))))
    return fields


def test_dictionary_matches_public_data_and_analysis():
    tables = {
        name: spec for name, spec in dictionary_tables().items() if not name.startswith('sqlite:')
    }
    public_paths = {
        path.relative_to(ROOT).as_posix()
        for path in (ROOT / 'data/public').rglob('*')
        if path.is_file() and '__pycache__' not in path.parts
    }
    assert set(PUBLIC_NON_DATA) <= public_paths
    analysis_paths = {
        path.relative_to(ROOT).as_posix()
        for path in (ROOT / 'docs').rglob('*')
        if path.suffix in {'.csv', '.json', '.geojson'} and path.is_file()
    }
    assert set(tables) == (public_paths - PUBLIC_NON_DATA.keys()) | analysis_paths
    for name, spec in tables.items():
        path = ROOT / name
        assert spec and all(spec.values()), name
        if path.suffix == '.csv':
            with path.open(encoding='utf-8-sig', newline='') as stream:
                assert set(spec) == {'CSV'}, name
                assert_fields_match(spec['CSV'], set(next(csv.reader(stream))), (name, 'CSV'))
            continue
        opener = gzip.open if path.suffix == '.gz' else open
        with opener(path, 'rt', encoding='utf-8') as stream:
            data = json.load(stream)
        for location, documented in spec.items():
            actual = record_fields(records_at(data, location))
            assert_fields_match(documented, actual, (name, location))


def test_dictionary_matches_v1_sqlite_tables(tmp_path):
    tables = {
        name.removeprefix('sqlite:'): spec
        for name, spec in dictionary_tables().items()
        if name.startswith('sqlite:')
    }
    app = create_app(
        db_path=tmp_path / 'dictionary.sqlite3', admin_token='dictionary-test-local-token'
    )
    with closing(app.state.db.connect()) as conn:
        schema = {
            row['name']
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
            if not row['name'].startswith('sqlite_')
        }
        assert set(tables) == schema - LEGACY_TABLES
        for name, spec in tables.items():
            columns = {
                row['name']
                for row in conn.execute('SELECT name FROM pragma_table_info(?)', (name,))
            }
            assert set(spec) == {'SQLite'}, name
            assert_fields_match(spec['SQLite'], columns, (name, 'SQLite'))


def test_optional_field_rule():
    sample = '\n'.join(
        [
            '### `docs/sample.json`',
            '#### `$`',
            '| 欄位 | 型別 | 單位 | 說明 |',
            '|---|---|---|---|',
            '| `required_key` | 文字 | — | 必備欄位。 |',
            '| `optional_key` | 文字 | — | （選用）條件成立時才出現。 |',
        ]
    )
    documented = parse_dictionary(sample)['docs/sample.json']['$']
    assert documented == {'required_key': False, 'optional_key': True}
    assert_fields_match(documented, {'required_key'})
    assert_fields_match(documented, {'required_key', 'optional_key'})
    with pytest.raises(AssertionError):
        assert_fields_match(documented, {'optional_key'})
    with pytest.raises(AssertionError):
        assert_fields_match(documented, {'required_key', 'unknown_key'})
    with pytest.raises(AssertionError):
        assert_fields_match(documented, {'required_key', 'optional_key', 'unknown_key'})
