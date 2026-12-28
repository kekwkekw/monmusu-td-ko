"""Shared operator entry point, following the gctrans command layout."""
import argparse
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))


def main(arguments=None):
    args = list(sys.argv[1:] if arguments is None else arguments)
    if not args or args[0] in {'-h', '--help'}:
        print('Usage: python tools/update/cli.py {novel|pro-batch|novel-api|novel-maintenance|intake|ui-intake|ui|master|manifests|crawl|finish-acquisition|index-remote|update-impact|round|image-battle|image-refresh|image-rebind|image-stage|inventory|extract|classify|verify-extraction|preflight|mod-package} ...')
        print('Novel: init, prepare, checkpoint, review, check, apply, status, verify, recover')
        print('Novel API: plan, status, run (explicit plan approval), import, handoff')
        print('Pro batch (offline): plan, export, import; apply uses the existing novel command')
        print('UI: export, check, apply, verify, status; manifests --check verifies public descriptors')
        print('Master (offline, separate lane): plan, export, check, apply, status')
        print('round prepare --previous DIR --out DIR [--current REMOTE] | round assemble --out DIR --destination dist/DIR')
        print('Use novel <action> --help for authoring options; --repo selects the workspace.')
        return 0
    command, *rest = args
    if command in {'novel', 'pro-batch', 'novel-api', 'novel-maintenance'}:
        if command == 'novel':
            import novel_workflow as workflow
        elif command == 'novel-api':
            import novel_api as workflow
        elif command == 'pro-batch':
            import pro_batch as workflow
        else:
            import novel_maintenance as workflow
        parser = argparse.ArgumentParser(add_help=False)
        parser.add_argument('--repo', type=Path, default=ROOT)
        known, forwarded = parser.parse_known_args(rest)
        return workflow.main(['--root', str(known.repo.resolve()), *forwarded])
    scripts = {'round': ('tools/update/round_pipeline.py', []),
               'intake': ('extractor/novel_intake.py', []), 'crawl': ('extractor/crawl.py', []),
               'index-remote': ('extractor/index_remote.py', []),
               'update-impact': ('tools/update/impact.py', []),
               'image-refresh': ('tools/image_refresh.py', []),
               'image-battle': ('tools/image_battle.py', []),
               'image-rebind': ('tools/image_rebind.py', []),
               'image-stage': ('tools/image_stage.py', []),
               'finish-acquisition': ('extractor/finish_acquisition.py', []),
               'inventory': ('extractor/run.py', ['inventory']), 'extract': ('extractor/run.py', ['extract']),
               'classify': ('extractor/classify_output.py', []), 'verify-extraction': ('extractor/verify.py', []),
               'preflight': ('tools/preflight.py', []), 'mod-package': ('tools/mod_package.py', []),
               'ui-intake': ('tools/ui_intake.py', []), 'ui': ('tools/ui_workflow.py', []),
               'master': ('tools/master_workflow.py', []),
               'manifests': ('tools/build_manifests.py', [])}
    if command not in scripts:
        raise SystemExit('Unknown command: ' + command)
    script, fixed = scripts[command]
    return subprocess.run([sys.executable, '-X', 'utf8', str(ROOT / script), *fixed, *rest], cwd=ROOT).returncode


if __name__ == '__main__':
    raise SystemExit(main())
