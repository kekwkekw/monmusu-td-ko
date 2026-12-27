"""Adapt user-supplied lettering designs to the ten native UI sprite canvases.

Extracts/cleans artwork and recomposes it against preserved game geometry.
No font identity is asserted for the generated design references.
No installation, publication or runtime review is performed by this command.
"""
import hashlib
import json
import argparse
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageFilter, ImageDraw

from render_ui_images import coons_background, comparison, centered

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / 'work/images/first10/chat-option1'
OUT = BASE / 'adapted'
SCALE = 4


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def clean_components(mask, minimum=100):
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), 8)
    kept = np.zeros(mask.shape, np.uint8)
    for i in range(1, count):
        if stats[i, cv2.CC_STAT_AREA] >= minimum:
            kept[labels == i] = 255
    return kept


def ref_letters(ref, mode):
    a = np.array(ref)
    if mode == 'footer':
        # Keep coherent opaque artwork, plus its narrow antialiased fringe.
        m = clean_components(a[:, :, 3] > 64, 3000)
        m = cv2.dilate(m, np.ones((7, 7), np.uint8))
        a[:, :, 3] = np.where(m, a[:, :, 3], 0)
        a[a[:, :, 3] == 0] = 0
        result = Image.fromarray(a)
        bounds = result.getbbox()
        return result.crop(bounds), list(bounds)
    h, w = a.shape[:2]
    if mode == 'gold':
        roi = (int(w*.19), int(h*.20), int(w*.82), int(h*.85))
        rgb = a[:, :, :3].astype(int)
        m = (rgb[:, :, 0] > 180) & (rgb[:, :, 1] > 110) & (rgb[:, :, 1]-rgb[:, :, 2] > 35) & (rgb[:, :, 0]-rgb[:, :, 1] > 8)
    elif mode == 'bubble':
        roi = (int(w*.12), int(h*.24), int(w*.91), int(h*.59))
        m = a[:, :, :3].max(axis=2) < 65
    else:
        roi = (int(w*.21), int(h*.35), int(w*.55), int(h*.63))
        m = a[:, :, :3].max(axis=2) < 145
    mask = np.zeros((h, w), np.uint8)
    x0, y0, x1, y1 = roi
    mask[y0:y1, x0:x1] = m[y0:y1, x0:x1]
    mask = clean_components(mask, 150)
    result = Image.fromarray(mask)
    bounds = result.getbbox()
    return result.crop(bounds), list(bounds)


def contour_label(mask, size, mode):
    mask = mask.resize((size[0]*SCALE, size[1]*SCALE), Image.Resampling.LANCZOS)
    stroke = 3 if mode == 'gold' else 1.5
    pad = 5*SCALE
    inner = Image.new('L', (mask.width+2*pad, mask.height+2*pad))
    inner.paste(mask, (pad, pad))
    outer = inner.filter(ImageFilter.MaxFilter(2*round(stroke*SCALE)+1))
    layer = Image.new('RGBA', inner.size)
    if mode == 'gold':
        shadow = Image.new('RGBA', inner.size, '#291d15')
        shadow.putalpha(outer); layer.alpha_composite(shadow, (0, 2*SCALE))
        rim = Image.new('RGBA', inner.size, '#3c2c21'); rim.putalpha(outer)
        layer.alpha_composite(rim)
        top, bottom = np.array([255, 225, 155]), np.array([255, 177, 66])
        t = np.clip((np.arange(inner.height)-pad)/max(1,mask.height-1), 0, 1)
        rgb = np.round(top[None,:]*(1-t[:,None])+bottom[None,:]*t[:,None]).astype('uint8')
        ink = Image.fromarray(np.broadcast_to(rgb[:,None,:], (inner.height,inner.width,3)).copy()).convert('RGBA')
    else:
        rim = Image.new('RGBA', inner.size, '#fffdf3'); rim.putalpha(outer);layer.alpha_composite(rim)
        ink = Image.new('RGBA', inner.size, '#090807' if mode == 'bubble' else '#554d44')
    ink.putalpha(inner);layer.alpha_composite(ink)
    layer = layer.crop(layer.getbbox())
    return layer.resize((round(layer.width/SCALE), round(layer.height/SCALE)), Image.Resampling.LANCZOS)


def bubble_plate(original):
    """Fit the unobscured cream bands, avoiding text and slanted frame edges."""
    a=np.array(original); h,w=a.shape[:2]; yy,xx=np.mgrid[:h,:w]
    x=(xx-w/2)/w;y=(yy-h/2)/h
    features=np.stack([np.ones_like(x),x,y,x*y,x*x,y*y],axis=-1)
    samples=(xx>=30)&(xx<=145)&(((yy>=12)&(yy<=16))|((yy>=50)&(yy<=53)))
    values=a[:,:,:3].astype(float)
    for _ in range(3):
        coeff=np.linalg.lstsq(features[samples],values[samples],rcond=None)[0]
        surface=features@coeff
        samples &= np.max(np.abs(surface-values),axis=2)<10
    plate=np.clip(np.round(surface),0,255).astype('uint8')
    mask=Image.new('L',(w*SCALE,h*SCALE));draw=ImageDraw.Draw(mask)
    polygon=[(25,16),(153,16),(162,34),(154,50),(23,50),(16,35)]
    draw.polygon([(px*SCALE,py*SCALE) for px,py in polygon],fill=255)
    mask=mask.resize((w,h),Image.Resampling.LANCZOS)
    weight=np.array(mask)[:,:,None]/255.0
    result=a.copy();result[:,:,:3]=np.round(plate*weight+values*(1-weight)).astype('uint8')
    return Image.fromarray(result)


def build(original_dir):
    manifest = json.loads((BASE/'import/manifest.json').read_text(encoding='utf-8'))
    refs = {Path(e['asset_id']).stem:e for e in manifest['reference_images']}
    draft = json.loads((ROOT/'work/images/first10/draft.json').read_text(encoding='utf-8'))
    records = []
    for folder in ['png', 'original', 'masks', 'lettering']:
        (OUT/folder).mkdir(parents=True, exist_ok=True)
    for e in draft['entries']:
        name=e['id']; info=refs[name]; source=BASE/'import'/info['sample_file']
        assert sha(source)==info['sample_sha256']
        original_path=original_dir/(name+'.png')
        original=Image.open(original_path).convert('RGBA')
        assert original.size==(e['width'],e['height'])==tuple(info['game_original_canvas_px'])
        ref=Image.open(source).convert('RGBA')
        if name.startswith('Footer_'):
            layer,crop=ref_letters(ref,'footer')
            height=44; width=min(e['width']-4,round(layer.width*height/layer.height))
            layer=layer.resize((width,height),Image.Resampling.LANCZOS)
            output=Image.new('RGBA',original.size);box=(0,0,*original.size)
            placement=centered(output,layer,(2,1,e['width']-2,47))
            method='Clean coherent reference artwork, crop transparent padding, fit lettering height/width and center on original canvas.'
        elif name=='Common_FontImageReceived':
            mask,crop=ref_letters(ref,'gold');layer=contour_label(mask,(112,34),'gold')
            box=(21,0,140,52);output=original.copy();output.paste((0,0,0,0),box)
            # Final border is clipped strictly to the JP lettering area.
            if layer.width>119:layer=layer.resize((119,layer.height),Image.Resampling.LANCZOS)
            placement=centered(output,layer,box)
            method='Reference gold glyph contours with thick dark outline/short extrusion; original side ornaments retained.'
        elif name=='Shop_ImageSpeechbubble1':
            mask,crop=ref_letters(ref,'bubble');layer=contour_label(mask,(129,27),'bubble')
            box=(13,13,165,53);output=bubble_plate(original)
            placement=centered(output,layer,(21,14,155,52));output.putalpha(original.getchannel('A'))
            method='Reference black glyph contours; full JP text plate reconstructed, original bubble contour/alpha retained.'
        else:
            mask,crop=ref_letters(ref,'sort');layer=contour_label(mask,(150,29),'sort')
            box=(23,5,252,42);output=coons_background(original,box)
            placement=centered(output,layer,(25,5,250,42));output.putalpha(original.getchannel('A'))
            method='Reference label glyph contours with cream outline; original button, OFF, arrows and alpha retained.'
        a=np.array(original);b=np.array(output); changed=np.any(a!=b,axis=2)
        allowed=np.zeros(changed.shape,bool);x0,y0,x1,y1=box;allowed[y0:y1,x0:x1]=True
        assert not np.any(changed & ~allowed),name
        output.save(OUT/'png'/(name+'.png'));original.save(OUT/'original'/(name+'.png'))
        layer.save(OUT/'lettering'/(name+'.png'))
        Image.fromarray((changed*255).astype('uint8')).save(OUT/'masks'/(name+'.png'))
        records.append({'id':name,'jp':e['jp'],'ko':e['ko'],'reference_sha256':sha(source),
                        'original_file':str(original_path),'original_file_sha256':sha(original_path),
                        'reference_crop':crop,'edit_box':list(box),'placement':placement,'method':method,
                        'size':list(output.size),'sha256':sha(OUT/'png'/(name+'.png')),
                        'outside_edit_box_unchanged':True,'alpha_unchanged':bool(np.array_equal(a[:,:,3],b[:,:,3])),
                        'runtime_status':'not_tested'})
    comparison(draft['entries'],OUT,subtitle='확대 2배 · 사용자 ChatGPT 시안의 글자 형태와 효과 · 실기용 크기 조정')
    result={'schema':'monmusu-adapted-designs-v1','source':'User-supplied ChatGPT design refs',
            'font_identity':'No exact font claim; supplied artwork/glyph contours are reused.',
            'renderer_sha256':sha(Path(__file__)),'entries':records}
    (OUT/'receipt.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(f'Adapted {len(records)} images to {OUT}')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--original-dir',type=Path,default=ROOT/'work/images/first10/v1/original')
    build(parser.parse_args().original_dir.resolve())
