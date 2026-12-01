"""以本機原始資料與版本庫快照重跑分析，預設將輸出及比對報告留在工作目錄。"""

import argparse
import csv
import gzip
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = Path('data/public')
POP = PUBLIC / 'population'
DOCS = Path('docs')
FIG = DOCS / 'figures'
REPORT = DOCS / 'reproduce-report.json'
RAW_W2 = Path('.local/w2')
RAW_PUBLIC = Path('.local/public-raw')
PARKS = RAW_W2 / 'osm-parks.json'
SUBWAY = RAW_W2 / 'osm-subway.json'
RESIDENTIAL = RAW_W2 / 'osm-residential.json'
AREA_SHP = Path('.local/statarea/boundaries/G97_63000_U0201_2015.shp')
AREA_XML = Path('.local/statarea/taipei-level1-age5.xml')
DOORPLATES = Path('.local/address/臺北市門牌位置數值資料_20261102.CSV')
BOUNDARIES = POP / 'villages-2026-10.geojson'
VILLAGES = POP / 'villages-2026-10.csv'
QA = POP / 'qa-2026-10.json'
CATALOG = PUBLIC / 'catalog.json'
SOURCES = PUBLIC / 'sources.json'
REVIEWED = PUBLIC / 'reviewed-coordinates.json'
GRAPH = PUBLIC / 'walking-graph.json.gz'
OVERPASS = PUBLIC / 'osm-overpass.json.gz'
OSM_PARKS = PUBLIC / 'osm-park-destinations.json'
ORIGINS = POP / 'origins-2026-10.json'
ALL_NODES = POP / 'origins-all-nodes-2026-10.json'
DAYTIME = POP / 'daytime-mrt-2026-10.json'
ACCESS = DOCS / 'w3-access.json'
ACCESS_CSV = DOCS / 'w3-access-villages.csv'
SUPPLY = DOCS / 'w3-supply.json'
SUPPLY_CSV = DOCS / 'w3-supply-villages.csv'
POP_CHECK = DOCS / 'population-check.json'
PUBLIC_CHECK = DOCS / 'public-snapshot-check.json'
HISTORICAL_CANDIDATES = DOCS / 'w2-park-candidates.json'
REMAINING_CANDIDATES = DOCS / 'w2-park-candidates-remaining.json'
HISTORICAL_FILES = (
    (
        HISTORICAL_CANDIDATES,
        'W2 審核紀錄，不重跑（現行名冊已納入 21 處審核座標）。',
    ),
)
DAAN = DOCS / 'w4-daan-experiment.json'
DAAN_SENSITIVITY = DOCS / 'w4-daan-experiment-no-SA106-0038.json'
DAAN_CSV = DOCS / 'w4-daan-summary.csv'
DAAN_SENSITIVITY_CSV = DOCS / 'w4-daan-summary-no-SA106-0038.csv'
ADDRESS_INDEX = PUBLIC / 'addresses.json.gz'
STATIONS = PUBLIC / 'osm-stations.json'
PUBLIC_OUTPUTS = (
    CATALOG,
    SOURCES,
    GRAPH,
    PUBLIC / 'osm-places.json.gz',
    PUBLIC / 'accessibility.json',
    PUBLIC / 'shelters.csv',
    PUBLIC / 'unlocated.json',
)
SNAPSHOTS = (*PUBLIC_OUTPUTS, VILLAGES, BOUNDARIES, QA, REVIEWED, OVERPASS)


@dataclass(frozen=True)
class Step:
    name: str
    script: str
    args: tuple[str | Path, ...] = ()
    inputs: tuple[Path, ...] = ()
    raw_inputs: tuple[Path, ...] = ()
    outputs: tuple[Path, ...] = ()
    input_root: bool = False
    volatile: tuple[tuple[Path, tuple[str, ...]], ...] = ()
    offline_skip: str = ''


STEPS = (
    Step(
        'population_snapshot',
        'data/public/population/pipeline/rerun.sh',
        raw_inputs=tuple(
            POP / 'pipeline' / name for name in ('ages.full', 'city.zip', 'districts.csv')
        ),
        outputs=(VILLAGES, BOUNDARIES, QA),
        offline_skip='人口整備腳本需下載及 GDAL，離線重跑沿用已提交快照。',
    ),
    Step(
        'public_snapshot',
        'scripts/build_public_snapshot.py',
        (
            '--raw-dir',
            RAW_PUBLIC.as_posix(),
            '--osm',
            OVERPASS,
            '--reviewed',
            REVIEWED,
            '--output',
            PUBLIC,
        ),
        (OVERPASS, REVIEWED),
        tuple(
            RAW_PUBLIC / name
            for name in (
                'taipei_shelters.ods',
                'national_shelters.csv',
                'parks.json',
                'airraid.csv',
            )
        ),
        PUBLIC_OUTPUTS,
        volatile=(
            (
                SOURCES,
                (
                    'snapshot_at',
                    'version',
                    'sources.education.downloaded_at',
                    'sources.nfa.downloaded_at',
                    'sources.parks.downloaded_at',
                    'sources.airraid.downloaded_at',
                ),
            ),
        ),
    ),
    Step(
        'check_population',
        'scripts/check_population.py',
        ('--output', POP_CHECK),
        (VILLAGES, BOUNDARIES, QA, CATALOG),
        outputs=(POP_CHECK,),
        input_root=True,
    ),
    Step(
        'check_public_snapshot',
        'scripts/check_public_snapshot.py',
        ('--output', PUBLIC_CHECK),
        (CATALOG, SOURCES, GRAPH, PUBLIC / 'accessibility.json'),
        outputs=(PUBLIC_CHECK,),
        input_root=True,
        volatile=((PUBLIC_CHECK, ('elapsed_seconds',)),),
    ),
    Step(
        'match_osm_parks',
        'scripts/match_osm_parks.py',
        ('--osm', PARKS, '--output', REMAINING_CANDIDATES),
        (CATALOG, BOUNDARIES),
        (PARKS,),
        (REMAINING_CANDIDATES,),
        input_root=True,
    ),
    Step(
        'origins',
        'scripts/build_origins.py',
        (
            '--residential',
            RESIDENTIAL,
            '--graph',
            GRAPH,
            '--statarea-shp',
            AREA_SHP,
            '--statarea-xml',
            AREA_XML,
            '--output',
            ORIGINS,
        ),
        (VILLAGES, BOUNDARIES, GRAPH),
        (
            RESIDENTIAL,
            AREA_SHP,
            AREA_SHP.with_suffix('.dbf'),
            AREA_SHP.with_suffix('.cpg'),
            AREA_XML,
        ),
        (ORIGINS,),
        input_root=True,
    ),
    Step(
        'origins_all_nodes',
        'scripts/build_origins.py',
        (
            '--residential',
            RESIDENTIAL,
            '--graph',
            GRAPH,
            '--ignore-residential',
            '--output',
            ALL_NODES,
        ),
        (VILLAGES, BOUNDARIES, GRAPH),
        (RESIDENTIAL,),
        (ALL_NODES,),
        input_root=True,
    ),
    Step(
        'daytime',
        'scripts/build_daytime.py',
        (
            '--od',
            RAW_W2 / 'mrt/od-202610.csv',
            '--stations',
            SUBWAY,
            '--origins',
            ORIGINS,
            '--output',
            DAYTIME,
        ),
        (VILLAGES, BOUNDARIES, ORIGINS),
        (RAW_W2 / 'mrt/od-202610.csv', SUBWAY),
        (DAYTIME,),
        input_root=True,
    ),
    Step(
        'osm_parks',
        'scripts/build_osm_parks.py',
        (
            '--named',
            PARKS,
            '--unnamed',
            Path('.local/w3/osm-unnamed-parks.json'),
            '--output',
            OSM_PARKS,
        ),
        (CATALOG, REVIEWED, BOUNDARIES),
        (PARKS, Path('.local/w3/osm-unnamed-parks.json')),
        (OSM_PARKS,),
        input_root=True,
    ),
    Step(
        'address_index',
        'scripts/build_address_index.py',
        ('--raw', DOORPLATES, '--output', ADDRESS_INDEX),
        (CATALOG, BOUNDARIES),
        (DOORPLATES,),
        (ADDRESS_INDEX,),
        input_root=True,
        volatile=((ADDRESS_INDEX, ('meta.build_date',)),),
    ),
    Step(
        'card_stations',
        'scripts/build_card_stations.py',
        ('--raw', SUBWAY, '--query', RAW_W2 / 'subway-wide.overpassql', '--output', STATIONS),
        raw_inputs=(SUBWAY, RAW_W2 / 'subway-wide.overpassql'),
        outputs=(STATIONS,),
    ),
    Step(
        'access',
        'scripts/analyze_access.py',
        ('--output', ACCESS, '--villages-csv', ACCESS_CSV),
        (GRAPH, CATALOG, OSM_PARKS, ORIGINS, ALL_NODES, DAYTIME),
        outputs=(ACCESS, ACCESS_CSV),
        input_root=True,
    ),
    Step(
        'supply',
        'scripts/analyze_supply.py',
        ('--output', SUPPLY, '--villages-csv', SUPPLY_CSV),
        (GRAPH, CATALOG, ORIGINS),
        outputs=(SUPPLY, SUPPLY_CSV),
        input_root=True,
    ),
    Step(
        'daan',
        'scripts/run_daan_experiment.py',
        ('--output', DAAN, '--csv', DAAN_CSV),
        (GRAPH, CATALOG, BOUNDARIES, ORIGINS),
        outputs=(DAAN, DAAN_CSV),
        input_root=True,
    ),
    Step(
        'daan_without_sa106_0038',
        'scripts/run_daan_experiment.py',
        ('--exclude', 'SA106-0038', '--output', DAAN_SENSITIVITY, '--csv', DAAN_SENSITIVITY_CSV),
        (GRAPH, CATALOG, BOUNDARIES, ORIGINS),
        outputs=(DAAN_SENSITIVITY, DAAN_SENSITIVITY_CSV),
        input_root=True,
    ),
    Step(
        'w1_maps',
        'scripts/render_village_maps.py',
        ('--output-dir', FIG),
        (BOUNDARIES,),
        outputs=(FIG / 'w1-density.svg', FIG / 'w1-senior-share.svg'),
        input_root=True,
    ),
    Step(
        'w2_maps',
        'scripts/render_w2_maps.py',
        ('--output-dir', FIG),
        (BOUNDARIES, CATALOG, ORIGINS, DAYTIME),
        outputs=tuple(
            FIG / f'w2-{name}.svg' for name in ('density', 'senior-share', 'origins', 'daytime-mrt')
        ),
        input_root=True,
    ),
    Step(
        'w3_maps',
        'scripts/render_w3_maps.py',
        ('--output-dir', FIG),
        (BOUNDARIES, CATALOG, OSM_PARKS, ACCESS, ACCESS_CSV, SUPPLY, SUPPLY_CSV),
        outputs=tuple(
            FIG / f'w3-{name}.svg'
            for name in (
                'refuge-minutes',
                'refuge-school-minutes',
                'refuge-osm-parks-minutes',
                'shelter-unplaced',
                'refuge-unplaced',
            )
        ),
        input_root=True,
    ),
    Step(
        'key_numbers',
        'scripts/extract_key_numbers.py',
        ('--output', DOCS / 'key-numbers.json'),
        (
            POP_CHECK,
            VILLAGES,
            REVIEWED,
            CATALOG,
            PUBLIC_CHECK,
            SOURCES,
            ORIGINS,
            ALL_NODES,
            DAYTIME,
            OSM_PARKS,
            ACCESS,
            SUPPLY,
            DAAN,
            DAAN_SENSITIVITY,
            ADDRESS_INDEX,
            STATIONS,
        ),
        outputs=(DOCS / 'key-numbers.json',),
        input_root=True,
    ),
)
VOLATILE = dict(pair for step in STEPS for pair in step.volatile)


def compare_content(path, volatile):
    data = gzip.decompress(path.read_bytes()) if path.suffix == '.gz' else path.read_bytes()
    if volatile:
        document = json.loads(data)
        for key in volatile:
            *parents, leaf = key.split('.')
            record = document
            for parent in parents:
                record = record.get(parent, {})
            record.pop(leaf, None)
        return json.dumps(document, ensure_ascii=False, sort_keys=True).encode()
    return data


def difference(old, new, suffix):
    if suffix in {'.json', '.geojson'}:
        before, after = json.loads(old), json.loads(new)
        if isinstance(before, dict) and isinstance(after, dict):
            keys = sorted(
                k
                for k in before.keys() | after.keys()
                if (k in before) != (k in after) or before.get(k) != after.get(k)
            )
            if keys:
                return {'changed_keys': keys[:10], 'changed_key_count': len(keys)}
        if isinstance(before, list) and isinstance(after, list) and before != after:
            return {'old_records': len(before), 'new_records': len(after)}
    if suffix == '.csv':
        before, after = (
            list(csv.reader(io.StringIO(data.decode('utf-8-sig')))) for data in (old, new)
        )
        return {
            'old_rows_including_header': len(before),
            'new_rows_including_header': len(after),
            'first_changed_row': next(
                (i for i, (a, b) in enumerate(zip(before, after, strict=False), 1) if a != b),
                min(len(before), len(after)) + 1 if len(before) != len(after) else None,
            ),
        }
    return {'old_bytes': len(old), 'new_bytes': len(new)}


def compare(path, rebuilt, root=ROOT, volatile_map=VOLATILE):
    reference = root / path
    volatile = volatile_map.get(path, ())
    new = compare_content(rebuilt, ())
    stable = compare_content(rebuilt, volatile) if volatile else new
    result = {
        'path': path.as_posix(),
        'sha256': hashlib.sha256(stable).hexdigest(),
        'sha256_content': 'json_without_volatile_keys'
        if volatile
        else ('decompressed' if path.suffix == '.gz' else 'file'),
    }
    if volatile:
        result['volatile_keys'] = list(volatile)
    if not reference.is_file():
        return {**result, 'comparison': 'different', 'difference': {'reference': 'missing'}}
    old = compare_content(reference, ())
    suffix = path.with_suffix('').suffix if path.suffix == '.gz' else path.suffix
    reference_content = compare_content(reference, volatile) if volatile else old
    if old == new:
        result['comparison'] = 'identical'
    elif suffix in {'.json', '.geojson'} and json.loads(reference_content) == json.loads(stable):
        result['comparison'] = 'equivalent'
    else:
        result['comparison'] = 'different'
        result['difference'] = difference(reference_content, stable, suffix)
    return result


def changed_outputs(entries):
    return [
        Path(row['path'])
        for entry in entries
        for row in entry.get('outputs', ())
        if row.get('comparison') == 'different'
    ]


def write_outputs(entries, produced, report_path, root=ROOT):
    if any(entry.get('status') == 'failed' for entry in entries):
        return []
    written = []
    for path in changed_outputs(entries):
        source = produced.get(path)
        if source is None:
            continue
        shutil.copyfile(source, output_path(root, path))
        written.append(path)
    report_target = output_path(root, REPORT)
    if not report_target.is_file() or report_target.read_bytes() != report_path.read_bytes():
        shutil.copyfile(report_path, report_target)
        written.append(REPORT)
    return written


def fingerprint(path, source, origin):
    record = {'path': path.as_posix(), 'origin': origin}
    if not source.is_file():
        return {**record, 'sha256': None}
    volatile = VOLATILE.get(path, ())
    if origin == 'run' and (path.suffix == '.gz' or volatile):
        stable = compare_content(source, volatile)
        return {
            **record,
            'sha256': hashlib.sha256(stable).hexdigest(),
            'sha256_content': 'json_without_volatile_keys' if volatile else 'decompressed',
        }
    with source.open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    return {**record, 'sha256': digest}


def input_path(path, produced):
    return produced.get(path, ROOT / path)


def output_path(work, relative):
    path = work / relative
    if path.resolve() != path:
        raise ValueError('工作目錄輸出路徑不能含有符號連結')
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def run_step(step, work, produced):
    entry = {
        'name': step.name,
        'script': step.script,
        'inputs': [
            fingerprint(
                path, input_path(path, produced), 'run' if path in produced else 'committed'
            )
            for path in step.inputs
        ],
        'raw_inputs': [fingerprint(path, ROOT / path, 'raw') for path in step.raw_inputs],
        'outputs': [],
    }
    missing_raw = [row['path'] for row in entry['raw_inputs'] if row['sha256'] is None]
    missing_inputs = [row['path'] for row in entry['inputs'] if row['sha256'] is None]
    if missing_raw or step.offline_skip:
        return {
            **entry,
            'status': 'skipped',
            'reason': step.offline_skip or '缺少本機原始檔。',
            'missing_raw_inputs': missing_raw,
            'committed_fallbacks': [
                fingerprint(path, ROOT / path, 'committed') for path in step.outputs
            ],
        }
    if missing_inputs:
        return {**entry, 'status': 'failed', 'missing_inputs': missing_inputs}
    with tempfile.TemporaryDirectory(prefix='.step-', dir=work) as temp:
        stage = Path(temp)
        destination = stage / 'outputs'
        inputs = stage / 'inputs'
        command = [sys.executable, step.script]
        if step.input_root:
            for path in step.inputs:
                link = inputs / path
                link.parent.mkdir(parents=True, exist_ok=True)
                link.symlink_to(input_path(path, produced))
            command.extend(('--input-root', str(inputs)))
        for path in step.outputs:
            (destination / path).parent.mkdir(parents=True, exist_ok=True)
        for arg in step.args:
            if isinstance(arg, Path) and (
                arg in step.outputs or any(arg in path.parents for path in step.outputs)
            ):
                arg = destination / arg
            elif isinstance(arg, Path) and arg in produced:
                arg = produced[arg]
            command.append(str(arg))
        result = subprocess.run(
            command, cwd=ROOT, env={**os.environ, 'PYTHONHASHSEED': '0'}, check=False
        )
        if result.returncode:
            return {**entry, 'status': 'failed', 'exit_code': result.returncode}
        missing = [path.as_posix() for path in step.outputs if not (destination / path).is_file()]
        if missing:
            return {**entry, 'status': 'failed', 'missing_outputs': missing}
        entry['outputs'] = [compare(path, destination / path) for path in step.outputs]
        targets = {path: output_path(work, path) for path in step.outputs}
        for path, target in targets.items():
            (destination / path).replace(target)
        produced.update(targets)
    return {**entry, 'status': 'completed'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--list', action='store_true', help='列出步驟')
    parser.add_argument('--steps', help='以逗號指定步驟，未選的前置步驟沿用已提交輸入')
    parser.add_argument('--work-dir', type=Path, default=ROOT / '.local/reproduce/run')
    parser.add_argument(
        '--write', action='store_true', help='無失敗步驟時將有差異或新增的輸出寫回版本庫'
    )
    args = parser.parse_args()
    names = {step.name for step in STEPS}
    if args.list:
        for step in STEPS:
            print(f'{step.name}: {step.script}')
        return 0
    selected = set(args.steps.split(',')) if args.steps is not None else names
    if selected - names:
        parser.error('未知步驟：' + '、'.join(sorted(selected - names)))
    work = args.work_dir.resolve()
    if (
        ROOT.is_relative_to(work)
        or (work.is_relative_to(ROOT) and not work.is_relative_to(ROOT / '.local'))
        or any(
            work.is_relative_to(raw_root.resolve())
            for raw_root in (
                ROOT / '.local' / 'address',
                ROOT / '.local' / 'statarea',
                ROOT / '.local' / 'w2',
                ROOT / '.local' / 'w3',
                ROOT / RAW_PUBLIC,
            )
        )
        or work == ROOT / '.local'
    ):
        parser.error('請選擇獨立的工作目錄')
    work.mkdir(parents=True, exist_ok=True)
    produced = {}
    entries = []
    for step in STEPS:
        if step.name not in selected:
            continue
        started = perf_counter()
        print(f'[{step.name}]', flush=True)
        try:
            entry = run_step(step, work, produced)
        except (OSError, ValueError) as error:
            print(error, file=sys.stderr)
            entry = {
                'name': step.name,
                'script': step.script,
                'status': 'failed',
                'error_type': type(error).__name__,
            }
        elapsed = perf_counter() - started
        print(f'[{step.name}] {entry["status"]} ({elapsed:.2f} s)', flush=True)
        entries.append(entry)
    report = {
        'steps': entries,
        'committed_snapshot_inputs': [
            fingerprint(path, ROOT / path, 'committed') for path in SNAPSHOTS
        ],
        'historical_files': [
            {**fingerprint(path, ROOT / path, 'committed'), 'reason': reason}
            for path, reason in HISTORICAL_FILES
        ],
    }
    report_path = output_path(work, REPORT)
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8'
    )
    failed = any(entry['status'] == 'failed' for entry in entries)
    different = any(
        row['comparison'] == 'different' for entry in entries for row in entry.get('outputs', ())
    )
    if args.write and not failed:
        for path in write_outputs(entries, produced, report_path):
            print(f'written: {path.as_posix()}')
    print(report_path)
    return int(failed or different)


if __name__ == '__main__':
    sys.exit(main())
