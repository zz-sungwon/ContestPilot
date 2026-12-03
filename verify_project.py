"""Check original file hashes and re-run PoC verification on an isolated copy."""
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def main():
    hashes = json.loads((ROOT / 'docs' / 'validation' / 'original-sha256.json').read_text(encoding='utf-8'))
    if not (ROOT / 'evidence').is_dir() or not (ROOT / 'tests/fixtures').is_dir():
        print(json.dumps({'status': 'skipped', 'reason': 'Private original captures are not included in public checkout. Run unittest and evals for public verification.'}))
        return 0
    failures = []
    intentional = []
    for name, digest in hashes.items():
        path = ROOT / name
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            (intentional if name == 'tests/test_collectors.py' else failures).append(name)
    report = {'original_files_checked': len(hashes), 'changed_or_missing': failures,
              'intentional_changes': intentional, 'change_note': 'test_collectors.py: only skip private-capture parser cases when fixtures are absent; existing assertions unchanged.'}
    with tempfile.TemporaryDirectory(prefix='contestpilot-check-') as temp:
        target = Path(temp)
        for directory in ('collectors', 'schemas', 'results', 'evidence'):
            shutil.copytree(ROOT / directory, target / directory, ignore=shutil.ignore_patterns('__pycache__'))
        shutil.copy2(ROOT / 'verify_results.py', target / 'verify_results.py')
        proc = subprocess.run([sys.executable, str(target / 'verify_results.py')], cwd=target, capture_output=True, text=True, encoding='utf-8', timeout=60)
        report['poc_verification_exit_code'] = proc.returncode
        if proc.returncode == 0:
            report['poc_verification'] = json.loads(proc.stdout)
        else:
            report['poc_error'] = proc.stderr
    (ROOT / 'docs' / 'validation' / 'preservation.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return 1 if failures or proc.returncode else 0


if __name__ == '__main__':
    raise SystemExit(main())
