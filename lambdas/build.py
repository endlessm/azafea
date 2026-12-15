#!/usr/bin/env python3
# Copyright (c) 2026 - Endless
#
# This file is part of Azafea
#
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Build the Lambda deployment package: the functions and their dependencies, in one zip.

The zip is reproducible: the same sources and dependency versions give the same bytes.
"""

import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

HERE = Path(__file__).resolve().parent
# Lambda's python3.13 runtime; the dependencies must be pure Python or built for it.
PLATFORM_ARGS = [
    '--platform', 'manylinux2014_aarch64', '--platform', 'manylinux2014_x86_64',
    '--implementation', 'cp', '--python-version', '3.13', '--only-binary=:all:',
]
ZIP_DATE = (1980, 1, 1, 0, 0, 0)


def build(output: Path) -> str:
    with tempfile.TemporaryDirectory() as tmp:
        staging = Path(tmp)
        subprocess.run([
            sys.executable, '-m', 'pip', 'install', '--quiet', '--no-compile',
            '--target', str(staging), '--requirement', str(HERE / 'requirements.txt'),
            *PLATFORM_ARGS,
        ], check=True)
        shutil.copytree(HERE / 'azafea_lambdas', staging / 'azafea_lambdas',
                        ignore=shutil.ignore_patterns('__pycache__'))

        files = sorted(p for p in staging.rglob('*')
                       if p.is_file() and '__pycache__' not in p.parts)
        output.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as archive:
            for path in files:
                info = zipfile.ZipInfo(str(path.relative_to(staging)), ZIP_DATE)
                info.external_attr = 0o644 << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                archive.writestr(info, path.read_bytes())

    digest = hashlib.sha256(output.read_bytes()).hexdigest()
    output.with_name(output.name + '.sha256').write_text(f'{digest}  {output.name}\n')
    return digest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version', default=os.environ.get('VERSION', 'dev'))
    parser.add_argument('--output-dir', type=Path, default=HERE / 'dist')
    args = parser.parse_args()

    output = args.output_dir / f'azafea-lambdas-{args.version}.zip'
    print(f'{build(output)}  {output}')


if __name__ == '__main__':
    main()
