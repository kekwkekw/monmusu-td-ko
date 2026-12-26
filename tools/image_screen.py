"""Local, resumable Japanese OCR screening of every decoded image, with evidence.

OCR is candidate screening, not a semantic/visual review. Negative results remain
revisitable and cannot be interpreted as proof that an image contains no text.
"""
import argparse
import concurrent.futures
import gc
import hashlib
import json
import os
import re
import sqlite3
import time
from pathlib import Path

from image_intake import ROOT, database, js

HINT = re.compile(r'fontimage|text(?!ure)|charaname|banner|tutorial|howto|speechbubble|footer_image(?!.*icon)|title|logo|btnsort|announce|notice|caption|label', re.I)


def engine(models, cuda):
    handles = []
    if os.name == 'nt' and cuda:
        for name in [r'C:\Program Files\NVIDIA GPU Computing Toolkit\CUDA\v12.8\bin', r'C:\Program Files\NVIDIA\CUDNN\v9.24\bin\12.9']:
            if Path(name).is_dir():
                handles.append(os.add_dll_directory(name))
                os.environ['PATH'] = name + os.pathsep + os.environ['PATH']
    from rapidocr import RapidOCR, OCRVersion, ModelType
    params = {'Global.model_root_dir': str(models.resolve()), 'Global.use_cls': False, 'Global.text_score': .35,
              'Global.log_level': 'error', 'Det.ocr_version': OCRVersion.PPOCRV5, 'Det.model_type': ModelType.MOBILE,
              'Det.limit_type': 'max', 'Det.limit_side_len': 1280, 'Rec.ocr_version': OCRVersion.PPOCRV5,
              'Rec.model_type': ModelType.SERVER, 'EngineConfig.onnxruntime.use_cuda': cuda,
              'EngineConfig.onnxruntime.intra_op_num_threads': 2, 'EngineConfig.onnxruntime.inter_op_num_threads': 1,
              'EngineConfig.onnxruntime.cuda_ep_cfg.cudnn_conv_algo_search': 'HEURISTIC',
              'EngineConfig.onnxruntime.cuda_ep_cfg.cudnn_conv_use_max_workspace': '0',
              'EngineConfig.onnxruntime.cuda_ep_cfg.arena_extend_strategy': 'kSameAsRequested'}
    ocr = RapidOCR(params=params)
    ocr._dll_handles = handles
    return ocr


def screen(out, models, follow, cuda, workers=4):
    import numpy as np
    from PIL import Image, ImageStat
    db = sqlite3.connect(out / 'catalog.sqlite', timeout=30)
    result_db = sqlite3.connect(out / 'screen.sqlite', timeout=30)
    result_db.execute('pragma journal_mode=WAL')
    result_db.executescript('create table if not exists ocr(pixel text primary key,result text); create table if not exists metadata(key text primary key,value text);')
    db.execute('attach database ? as screening', (str(out / 'screen.sqlite'),))
    ocr = engine(models, cuda)
    previous = result_db.execute("select value from metadata where key='ocr_config'").fetchone()
    if previous:
        result_db.execute('insert or ignore into metadata values(?,?)', ('prior_config_' + hashlib.sha256(previous[0].encode()).hexdigest()[:12], previous[0]))
    result_db.execute('insert or replace into metadata values(?,?)', ('ocr_config', js({'rapidocr': '3.10.0', 'det': 'PP-OCRv5_mobile', 'rec': 'PP-OCRv5_server', 'threshold': .35, 'background': 240, 'small_image_scale': 3, 'cuda_requested': cuda, 'workers': workers, 'engine_refresh_every': 1000, 'cudnn_workspace': '32MB', 'arena_extend_strategy': 'kSameAsRequested', 'models': {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in models.glob('*.onnx')}})))
    result_db.commit()
    total = 0; started = time.monotonic()
    while True:
        rows = db.execute('''select d.pixel,d.width,d.height,group_concat(o.name,char(10)),min(d.details)
            from decoded d join objects o on o.id=d.id left join screening.ocr s on s.pixel=d.pixel
            where d.error is null and d.pixel is not null and s.pixel is null group by d.pixel order by d.rowid limit 500''').fetchall()
        if not rows:
            done = db.execute("select value from metadata where key='decode_complete'").fetchone()
            if not follow or done:
                break
            time.sleep(5)
            continue
        def process(row):
            pixel, width, height, names, details = row
            result = {'schema': 'monmusu-image-screen-v1', 'method': 'local_ocr_and_name_candidates', 'visual_review': 'pending', 'hint': bool(HINT.search(names))}
            try:
                if names.strip() and all(re.search(r'\bSDF\b.*\bAtlas\b', name, re.I) for name in names.splitlines()):
                    result.update(disposition='excluded_font_atlas', reason='Glyph atlas backing live text; preserve as font dependency.', texts=[], boxes=[])
                else:
                    im = Image.open(out / 'pixels' / (pixel + '.png')).convert('RGBA')
                    if im.getchannel('A').getbbox() is None or max(ImageStat.Stat(im).var) == 0:
                        result.update(disposition='excluded_empty', reason='Fully transparent or constant-color pixels.', texts=[], boxes=[])
                    else:
                        scale = 3 if height < 128 and width < 1500 else 1
                        if scale != 1:
                            im = im.resize((width * scale, height * scale), Image.Resampling.LANCZOS)
                        bg = Image.new('RGBA', (im.width + 32, im.height + 32), (240,240,240,255))
                        bg.alpha_composite(im, (16,16))
                        found = ocr(np.asarray(bg.convert('RGB'))[:,:,::-1].copy())
                        texts = list(found.txts or [])
                        boxes = [] if found.boxes is None else [((box - 16) / scale).tolist() for box in found.boxes]
                        result.update(texts=texts, scores=[float(s) for s in (found.scores or [])], boxes=boxes)
                        if texts:
                            result.update(disposition='text_candidate', reason='OCR detected text; original wording and presence require visual confirmation.')
                        elif result['hint']:
                            result.update(disposition='visual_candidate', reason='Name/path suggests text despite no OCR recognition.')
                        else:
                            result.update(disposition='no_text_detected', reason='No OCR result; this is not a verified no-text determination.')
            except Exception as exc:
                result.update(disposition='screen_error', reason=type(exc).__name__ + ': ' + str(exc), texts=[], boxes=[])
            return pixel, result
        # Keep persistence on this thread and bound concurrent inference memory.
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            for pixel, result in pool.map(process, rows, buffersize=workers * 2):
                result_db.execute('insert or replace into ocr values(?,?)', (pixel, js(result)))
                total += 1
                if total % 25 == 0:
                    result_db.commit()
                    print(js({'stage': 'screen', 'this_run': total, 'seconds': round(time.monotonic()-started), 'last': result['disposition']}), flush=True)
        result_db.commit()
        if total % 1000 == 0:
            # Highly variable atlas/banner shapes can leave large CUDA arenas
            # resident for the entire corpus. Release sessions between batches.
            ocr = None
            gc.collect()
            ocr = engine(models, cuda)
    print(js({'stage': 'screen_complete', 'this_run': total, 'seconds': round(time.monotonic()-started)}), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, default=ROOT / 'work/images/20261028')
    parser.add_argument('--models', type=Path, default=ROOT / 'work/images/models')
    parser.add_argument('--follow', action='store_true')
    parser.add_argument('--cpu', action='store_true')
    parser.add_argument('--workers', type=int, default=4, choices=range(1, 9))
    args = parser.parse_args()
    screen(args.out, args.models, args.follow, not args.cpu, args.workers)
