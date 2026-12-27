"""R1/R1.1 manifest rollback; dry run by default. Stop all other workspace writers first.

Use the matching bundle's CHANGE_MANIFEST.json and rollback_before/ directory.
All preconditions remain active under python -O. This script never resets Git.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path


def require(value, message):
    if not value:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def rollback(root, bundle, apply=False):
    root, bundle = root.resolve(), bundle.resolve()
    manifest = json.loads((bundle / 'CHANGE_MANIFEST.json').read_bytes())
    require(isinstance(manifest, dict) and manifest, 'Invalid change manifest')
    todo = []
    for name, values in manifest.items():
        require(isinstance(name, str) and not Path(name).is_absolute() and ':' not in name and '\\' not in name
                and '..' not in Path(name).parts and name.split('/')[0] in ('tools', 'docs'), 'Unsafe rollback path')
        target = (root / name).resolve()
        old = (bundle / 'rollback_before' / name).resolve()
        require(target.is_relative_to(root) and old.is_relative_to(bundle / 'rollback_before'), 'Rollback path escaped root')
        require(not target.exists() or target.is_file(), 'Rollback target is not a file')
        require(set(values) == {'before', 'after'} and isinstance(values['after'], str), 'Invalid rollback hashes')
        require(sha(old) == values['before'], 'Rollback input changed: ' + name)
        current = sha(target)
        require(current in (values['before'], values['after']), 'Later edit detected; manual merge required: ' + name)
        if current == values['after']:
            todo.append((target, old, values))
    # Complete preflight before any write. Concurrent writers must be stopped;
    # each immediate preimage is rechecked and every replacement is atomic.
    if apply:
        for target, old, values in todo:
            require(sha(target) == values['after'], 'Concurrent edit: ' + str(target))
            if values['before'] is None:
                target.unlink()  # Single, hash-bound path within the requested workspace.
            else:
                temporary = target.with_name(target.name + '.r1-rollback.tmp')
                require(not temporary.exists(), 'Unfinished rollback temp; inspect first')
                with temporary.open('xb') as stream:
                    stream.write(old.read_bytes())
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temporary, target)
    return {'status': 'ROLLED_BACK' if apply else 'DRY_RUN_OK', 'files': len(todo)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--bundle', type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    try:
        print(json.dumps(rollback(args.root, args.bundle, args.apply)))
        return 0
    except (ValueError, OSError, KeyError, TypeError) as error:
        print(json.dumps({'status': 'ROLLBACK_BLOCKED', 'reason': str(error)}))
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
