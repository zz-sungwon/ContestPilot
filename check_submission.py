"""Inspect exactly the staged Git files, without printing possible secret values."""
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FORBIDDEN_DIRS = {'.venv', '__pycache__', 'user_data', 'runs', 'evidence', 'results', 'logs', 'build', 'dist'}
PATTERNS = {
    'google_api_key': re.compile(r'AIza[0-9A-Za-z_-]{35}'),
    'openai_key': re.compile(r'\bsk-(?:proj-|svcacct-)?[0-9A-Za-z_-]{20,}'),
    'github_token': re.compile(r'\b(?:gh[pousr]_[0-9A-Za-z]{30,}|github_pat_[0-9A-Za-z_]{40,})'),
    'aws_access_key': re.compile(r'\b(?:AKIA|ASIA)[0-9A-Z]{16}\b'),
    'private_key': re.compile(r'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----'),
    'credential_url': re.compile(r'https?://[^\s/@:]+:[^\s/@]+@'),
}


def main():
    files = subprocess.check_output(['git', 'ls-files', '--cached', '-z'], cwd=ROOT).decode('utf-8').split('\0')
    findings = []
    count = 0
    for name in filter(None, files):
        count += 1
        path = Path(name)
        parts = path.parts
        if (set(parts) & FORBIDDEN_DIRS or parts[:2] in (('tests', 'fixtures'), ('evals', 'artifacts'), ('docs', 'local'))
                or (path.name.startswith('.env') and path.name != '.env.example')
                or path.name == 'secrets.toml' or path.suffix.lower() in ('.bin', '.pem', '.key', '.p12', '.pfx', '.exe', '.zip')):
            findings.append({'file': name, 'rule': 'excluded_path'})
        body = subprocess.check_output(['git', 'show', ':' + name], cwd=ROOT)
        if len(body) > 50 * 1024 * 1024:
            findings.append({'file': name, 'rule': 'large_file'})
        if b'\0' in body:
            continue
        content = body.decode('utf-8', errors='replace')
        for rule, pattern in PATTERNS.items():
            for match in pattern.finditer(content):
                # Explicitly synthetic test tokens are not live credentials.
                if any(word in match.group().lower() for word in ('test', 'fake', 'placeholder')):
                    continue
                findings.append({'file': name, 'line': content.count('\n', 0, match.start()) + 1, 'rule': rule})
    report = {'scope': 'staged Git contents only; patterns do not prove absence of all possible secrets',
              'files_checked': count, 'findings': findings, 'passed': not findings}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
