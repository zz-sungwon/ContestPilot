"""Produce a portable Windows release. Build dependency: requirements-build.txt."""
import hashlib
import json
import subprocess
import sys
import zipfile
from datetime import datetime
from pathlib import Path
from desktop import icon_image

ROOT = Path(__file__).resolve().parent


def main():
    assets = ROOT / 'assets'
    assets.mkdir(exist_ok=True)
    icon = assets / 'contestpilot.ico'
    icon_image().save(icon, sizes=[(16,16), (32,32), (48,48), (64,64)])
    # Use a new directory: never overwrite a running release or its user_data.
    output = ROOT.parent / 'dist' / ('windows-gemini-' + datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
    command = [sys.executable, '-m', 'PyInstaller', '--noconfirm', '--onedir', '--windowed',
               '--name', 'ContestPilot', '--icon', str(icon), '--distpath', str(output),
               '--workpath', str(ROOT / 'build' / 'desktop'), '--specpath', str(ROOT / 'build'),
               '--hidden-import', 'pystray._win32', '--add-data', f'{ROOT / "config.json"};.',
               '--exclude-module', 'streamlit', '--exclude-module', 'numpy', '--exclude-module', 'pandas',
               '--exclude-module', 'matplotlib', '--exclude-module', 'scipy', '--exclude-module', 'IPython']
    for site in ('linkareer', 'allforyoung', 'campuspick'):
        from tools.offline import offline_path
        # Package synthetic examples when private captures are absent.
        data = offline_path(ROOT, site)
        command += ['--add-data', f'{data};{data.parent.name}']
    command += [str(ROOT / 'desktop.py')]
    subprocess.run(command, cwd=ROOT, check=True)
    release = output / 'ContestPilot'
    (release / '사용방법.txt').write_text((ROOT / 'docs' / 'DESKTOP.txt').read_text(encoding='utf-8'), encoding='utf-8-sig')
    target = ROOT.parent / 'dist' / 'ContestPilot-Windows-Gemini.zip'
    with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED) as archive:
        for source in sorted(release.rglob('*')):
            if source.is_file() and 'user_data' not in source.relative_to(release).parts:
                archive.write(source, 'ContestPilot/' + source.relative_to(release).as_posix())
    with zipfile.ZipFile(target) as archive:
        assert archive.testzip() is None
        assert 'ContestPilot/ContestPilot.exe' in archive.namelist()
    report = {'file': target.name, 'bytes': target.stat().st_size, 'sha256': hashlib.sha256(target.read_bytes()).hexdigest(),
              'python_required': False, 'architecture': 'Windows x64', 'signed': False,
              'release_directory': release.relative_to(ROOT.parent).as_posix()}
    (ROOT.parent / 'dist' / 'windows-gemini-manifest.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps(report), flush=True)


if __name__ == '__main__':
    main()
