"""Resume the current acquisition and atomically write the matching remote provenance."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from acquisition import acquisition_lock, write_rows
from configuration import DEFAULT_CONFIG, load_config
from crawl import REMOTE, run
from run import OUTPUT, enumerate_source, hash_input


def finish(remote, out, game_root, workers, reuse=None):
    if run(remote, game_root, workers, reuse_inventory=reuse):
        raise RuntimeError('Remote failures remain. See acquisition.jsonl')
    with acquisition_lock(remote):
        out.mkdir(parents=True, exist_ok=True)
        source = {'mode': 'acquisition', 'label': 'current_remote',
                  'root': remote / 'acquisition-final.jsonl'}
        with ThreadPoolExecutor(max_workers=workers) as pool:
            write_rows(out / 'remote-inputs.jsonl',
                       pool.map(hash_input, enumerate_source(source), buffersize=workers*4))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, default=DEFAULT_CONFIG)
    parser.add_argument('--remote', type=Path, default=REMOTE)
    parser.add_argument('--output', type=Path, default=OUTPUT)
    parser.add_argument('--workers', type=int, default=8)
    parser.add_argument('--reuse-inventory', type=Path)
    args = parser.parse_args()
    finish(args.remote, args.output, Path(load_config(args.config)['game_root']),
           args.workers, args.reuse_inventory)


if __name__ == '__main__':
    main()
