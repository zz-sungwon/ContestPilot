"""Build private reproducibility bundle and public source-only bundle."""
import hashlib
import json
import subprocess
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def main():
    destination = ROOT.parent / 'dist'
    destination.mkdir(exist_ok=True)
    live_path = ROOT / 'docs' / 'validation' / 'live-smoke.json'
    keep_runs = set()
    if live_path.exists():
        keep_runs.add(json.loads(live_path.read_text(encoding='utf-8'))['run_id'])
    expanded = ROOT / 'docs/validation/expanded-live.json'
    if expanded.exists():
        keep_runs.add(json.loads(expanded.read_text(encoding='utf-8'))['run_id'])
    report_path = ROOT / 'evals' / 'artifacts' / 'report.json'
    eval_ids = set()
    if report_path.exists():
        eval_ids = {c['run_id'] for c in json.loads(report_path.read_text(encoding='utf-8'))['cases']}
    manifest = []
    public_files = set(subprocess.check_output(['git', 'ls-files', '--cached', '--others', '--exclude-standard', '-z'], cwd=ROOT).decode('utf-8').split('\0'))
    for public in (False, True):
        path = destination / ('ContestPilot-public-source.zip' if public else 'ContestPilot-complete.zip')
        count = 0
        with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as archive:
            for source in sorted(ROOT.rglob('*')):
                if not source.is_file():
                    continue
                relative = source.relative_to(ROOT)
                parts = relative.parts
                if parts[:2] == ('docs', 'local'):
                    continue
                if public and relative.as_posix() not in public_files:
                    continue
                if any(p in ('.venv', '__pycache__', '.git', '.pytest_cache', 'dist', 'build', 'user_data') for p in parts):
                    continue
                if source.name.startswith('.env') and source.name != '.env.example':
                    continue
                if source.name == 'demo-output.json':
                    continue
                if parts[0] == 'runs' and (len(parts) < 2 or parts[1] not in keep_runs):
                    continue
                if parts[:3] == ('evals', 'artifacts', 'runs') and (len(parts) < 4 or parts[3] not in eval_ids):
                    continue
                if public and (parts[0] in ('results', 'evidence', 'logs', 'runs') or parts[:2] == ('tests', 'fixtures') or parts[:2] == ('evals', 'artifacts')):
                    continue
                archive.write(source, 'contest-agent/' + relative.as_posix())
                count += 1
        with zipfile.ZipFile(path) as archive:
            assert archive.testzip() is None
            assert not any('.venv/' in n or '__pycache__/' in n for n in archive.namelist())
            assert 'contest-agent/app.py' in archive.namelist()
            assert 'contest-agent/.streamlit/config.toml' in archive.namelist()
        manifest.append({'file': path.name, 'files': count, 'bytes': path.stat().st_size,
                         'sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
                         'scope': 'public source without captures' if public else 'private source + user supplied PoC + current validation evidence'})
    (destination / 'manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    print(json.dumps(manifest, indent=2))


if __name__ == '__main__':
    main()
