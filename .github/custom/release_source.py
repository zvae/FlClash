"""Carry fork fixes and upstream gitlinks into the release source commit."""

import argparse
from pathlib import Path
import subprocess


def restore_gitlinks(root: Path, reference: str) -> None:
    tree = subprocess.check_output(['git', 'ls-tree', '-rz', reference], cwd=root)
    for entry in tree.split(b'\0'):
        if not entry:
            continue
        metadata, path = entry.split(b'\t', 1)
        mode, _, sha = metadata.decode().split()
        if mode == '160000':
            subprocess.run(
                ['git', 'update-index', '--add', '--cacheinfo', mode, sha, path.decode()],
                cwd=root, check=True,
            )


def apply_patches(root: Path) -> None:
    version = next(
        line.split(':', 1)[1].strip().split('+')[0]
        for line in (root / 'pubspec.yaml').read_text().splitlines()
        if line.startswith('version:')
    )
    for patch in sorted((root / '.github/custom/patches').glob(f'v{version}-*.patch')):
        subprocess.run(['git', 'apply', '--check', str(patch.resolve())], cwd=root, check=True)
        subprocess.run(['git', 'apply', str(patch.resolve())], cwd=root, check=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=['patch', 'restore-gitlinks'])
    parser.add_argument('--reference')
    args = parser.parse_args()
    if args.operation == 'patch':
        apply_patches(Path.cwd())
    else:
        if not args.reference:
            parser.error('--reference is required for restore-gitlinks')
        restore_gitlinks(Path.cwd(), args.reference)


if __name__ == '__main__':
    main()
