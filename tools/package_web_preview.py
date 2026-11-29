from pathlib import Path
import shutil
import hashlib

source = Path('web')
target = Path('release/VEKTALE-I-PUBLIC-PREVIEW/web')
target.mkdir(parents=True, exist_ok=True)
for path in source.rglob('*'):
    if path.is_file():
        dest = target / path.relative_to(source)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, dest)
files = sorted(p for p in target.rglob('*') if p.is_file() and p.name != 'SHA256SUMS.txt')
(target / 'SHA256SUMS.txt').write_text(''.join(f'{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.relative_to(target).as_posix()}\n' for p in files), encoding='utf-8')
print(f'Packaged {len(files)} files and SHA256SUMS.txt in {target}')
