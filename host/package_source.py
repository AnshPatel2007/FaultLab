"""Create and verify a source-only ZIP; never include local builds, evidence or credentials."""
from __future__ import annotations
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import stat
import zipfile

ROOT = Path(__file__).resolve().parents[1]
ROOT_FILES = ('.gitattributes', '.gitignore', 'CMakeLists.txt', 'LICENSE', 'README.md')
SOURCE_DIRS = ('cmake', 'contracts', 'docs', 'examples', 'host', 'scripts', 'src', 'tests', 'ui')
SUFFIXES = {'.c', '.h', '.cmake', '.json', '.md', '.py', '.ps1', '.cjs', '.html', '.js', '.css'}
# README screenshots only: flat docs/images/*.png, each bounded in size.
IMAGE_DIR = ('docs', 'images')
MAX_IMAGE_BYTES = 1024 * 1024
REQUIRED = {*ROOT_FILES, 'src/ipc_check.c', 'host/workbench.py', 'scripts/build.ps1',
            'contracts/ipc-service-v1.json', 'ui/index.html'}
MANIFEST = 'SOURCE_MANIFEST.json'
MAX_BYTES = 32 * 1024 * 1024


def is_image(name):
    p = PurePosixPath(name)
    return ((p.suffix == '.png' and len(p.parts) == 3 and p.parts[:2] == IMAGE_DIR) or
            (p.suffix == '.svg' and len(p.parts) == 2 and p.parts[0] == 'ui'))  # workbench icon


def allowed(name):
    p = PurePosixPath(name)
    return (name in ROOT_FILES or (len(p.parts)>1 and p.parts[0] in SOURCE_DIRS and
            (p.suffix in SUFFIXES or is_image(name)) and
            all(part not in {'.','..','__pycache__'} and not part.startswith('.') for part in p.parts)))


def collect(root):
    root = Path(root).resolve()
    result = {}
    def visit(path):
        if path.is_symlink() or path.is_junction(): raise ValueError('Source links/junctions are not packaged: '+str(path))
        if not path.resolve().is_relative_to(root): raise ValueError('Source escaped project root')
        if path.is_dir():
            for child in sorted(path.iterdir()):
                if child.name == '__pycache__': continue
                visit(child)
        elif path.is_file():
            name = path.relative_to(root).as_posix()
            if not allowed(name): raise ValueError('Unexpected file in source tree: '+name)
            data = path.read_bytes()
            signature = b'<svg' if name.endswith('.svg') else b'\x89PNG\r\n\x1a\n'
            if is_image(name) and (len(data) > MAX_IMAGE_BYTES or not data.startswith(signature)):
                raise ValueError('Image is not a bounded PNG/SVG in its allowed directory: '+name)
            result[name] = data
        else: raise ValueError('Not a regular source file: '+str(path))
    for name in (*ROOT_FILES, *SOURCE_DIRS): visit(root/name)
    if not REQUIRED <= result.keys(): raise ValueError('Required source files are missing')
    if len(result)>2000 or sum(map(len,result.values()))>MAX_BYTES: raise ValueError('Unexpected source package size')
    if len({name.casefold() for name in result}) != len(result): raise ValueError('Case-insensitive path collision')
    return result


def package(root, output):
    files = collect(root)
    manifest = {'schema_version':1, 'kind':'faultlab-source', 'files':[
        dict(path=name,bytes=len(data),sha256=hashlib.sha256(data).hexdigest()) for name,data in sorted(files.items())]}
    files[MANIFEST] = (json.dumps(manifest,indent=2)+'\n').encode()
    output = Path(output)
    output.parent.mkdir(parents=True,exist_ok=True)
    # Exclusive creation: preserve every earlier release artifact.
    with output.open('xb') as stream, zipfile.ZipFile(stream,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=9) as archive:
        for name,data in sorted(files.items()):
            entry = zipfile.ZipInfo(name,date_time=(1980,1,1,0,0,0))
            entry.create_system=3; entry.external_attr=(stat.S_IFREG|0o644)<<16
            entry.compress_type=zipfile.ZIP_DEFLATED
            archive.writestr(entry,data,compresslevel=9)
    return verify(output)


def verify(archive_path):
    with zipfile.ZipFile(archive_path) as archive:
        entries=archive.infolist()
        if len(entries)>2001 or sum(e.file_size for e in entries)>MAX_BYTES+1024*1024: raise ValueError('Archive too large')
        names=[e.filename for e in entries]
        if len(names)!=len(set(n.casefold() for n in names)): raise ValueError('Duplicate archive path')
        for e in entries:
            name=e.filename
            if ('\\' in name or ':' in name or str(PurePosixPath(name))!=name or
                    name.startswith('/') or '..' in PurePosixPath(name).parts or
                    (name!=MANIFEST and not allowed(name)) or
                    stat.S_IFMT(e.external_attr>>16) not in (0,stat.S_IFREG)):
                raise ValueError('Unexpected archive entry: '+name)
        if MANIFEST not in names: raise ValueError('Missing source manifest')
        manifest=json.loads(archive.read(MANIFEST))
        if manifest.get('schema_version')!=1 or manifest.get('kind')!='faultlab-source': raise ValueError('Unknown source manifest')
        records=manifest.get('files',[])
        if not isinstance(records,list) or any(not isinstance(r,dict) for r in records): raise ValueError('Invalid manifest records')
        expected={r.get('path') for r in records}
        if len(expected)!=len(records) or expected!=set(names)-{MANIFEST} or not REQUIRED<=expected:
            raise ValueError('Manifest file set differs from archive')
        for r in records:
            data=archive.read(r['path'])
            if type(r.get('bytes')) is not int or len(data)!=r['bytes'] or hashlib.sha256(data).hexdigest()!=r.get('sha256'):
                raise ValueError('Source hash/size mismatch: '+r['path'])
    return dict(files=len(records),bytes=sum(r['bytes'] for r in records),sha256=hashlib.sha256(Path(archive_path).read_bytes()).hexdigest())


def extract(archive_path, destination):
    summary=verify(archive_path)
    destination=Path(destination)
    # Require a new directory. No deletion, overwrite or merge with an old build.
    destination.mkdir(parents=True,exist_ok=False)
    root=destination.resolve()
    with zipfile.ZipFile(archive_path) as archive:
        for entry in archive.infolist():
            path=destination.joinpath(*PurePosixPath(entry.filename).parts)
            if not path.resolve().is_relative_to(root): raise ValueError('Extraction escaped destination')
            path.parent.mkdir(parents=True,exist_ok=True)
            with path.open('xb') as output: output.write(archive.read(entry))
    return summary


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path)
    parser.add_argument('--verify',type=Path)
    parser.add_argument('--extract-to',type=Path)
    args=parser.parse_args()
    if args.extract_to and not args.verify: parser.error('--extract-to requires --verify')
    if args.verify and args.output: parser.error('Use --verify or --output, not both')
    if args.verify:
        summary=extract(args.verify,args.extract_to) if args.extract_to else verify(args.verify)
    else:
        output=args.output or ROOT/'artifacts'/('source-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))/'FaultLab-source.zip'
        summary=package(ROOT,output)
        with output.with_suffix('.zip.sha256').open('x',encoding='ascii') as checksum:
            checksum.write(summary['sha256']+'  '+output.name+'\n')
        print('Package: '+str(output))
    print(json.dumps(summary,indent=2))
    return 0


if __name__=='__main__': raise SystemExit(main())
