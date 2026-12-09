"""Prepare the GitHub Windows runner from the existing pinned build inputs."""
from hashlib import file_digest
import json
from pathlib import Path
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
from urllib.request import urlretrieve
from zipfile import ZipFile

REPO = Path(__file__).resolve().parents[1]
LOCKS = REPO / 'maintenance/locks'
TOOLS = {
    'wix314.zip': 'https://github.com/wixtoolset/wix3/releases/download/wix3141rtm/wix314-binaries.zip',
    'pglite-0.6.3.tgz': 'https://registry.npmjs.org/@electric-sql/pglite/-/pglite-0.6.3.tgz',
}


def prepare(base, profiles):
    env = base / '.artarchive-env'
    hashes = json.loads((LOCKS / 'toolkit.json').read_bytes())['files']
    if 'backend' in profiles:
        with TemporaryDirectory() as temp:
            for name, url in TOOLS.items():
                archive = Path(temp) / name
                urlretrieve(url, archive)
                with archive.open('rb') as stream:
                    if file_digest(stream, 'sha256').hexdigest() != hashes[name]:
                        raise ValueError(f'Tool checksum mismatch: {name}')
                if name.endswith('.zip'):
                    with ZipFile(archive) as bundle:
                        bundle.extractall(env / 'wix')
                else:
                    with tarfile.open(archive) as bundle:
                        bundle.extractall(env / 'postgres', filter='data')
    for profile in profiles:
        destination = env / profile
        subprocess.run([sys.executable, '-m', 'venv', destination], check=True)
        pip = [destination / 'Scripts/python.exe', '-m', 'pip', '--isolated', '--disable-pip-version-check']
        subprocess.run([*pip, 'install', '--only-binary=:all:', '--no-deps', '--require-hashes',
                        '-r', LOCKS / f'{profile}-win312.txt'], check=True)
        subprocess.run([*pip, 'check'], check=True)


if __name__ == '__main__':
    prepare(Path(sys.argv[1]), ('desktop',) if sys.argv[2:] == ['--signing-only'] else ('backend', 'desktop'))
