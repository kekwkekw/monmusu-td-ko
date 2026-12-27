"""Render the user-approved first ten UI images locally, without installation.

Uses the actual Maple/RHR font files. Source snapshots and linked screening PNGs
are never edited. Background covered by Japanese text is reconstructed only in
documented rectangles; pixels outside those rectangles remain byte-identical.
"""
import argparse
import hashlib
import json
import sqlite3
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
SCALE = 4
FONTS = {
    'decorative': ROOT / 'work/font-ab-20261102/downloads/maple/Maplestory Bold.ttf',
    'general_ui': ROOT / 'work/font-study-20261101/fonts/ResourceHanRoundedKR-Bold.ttf',
}
FONT_HASHES = {
    'decorative': 'd57eaff48a793ff872a0f33bba2943d058d07c81ed64c68054858a287b85811a',
    'general_ui': '796587d75f77924294637ca3c2e0a79a5b257a1f753f99a24aa046f87daa62eb',
}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def coons_background(original, box):
    """Interpolate a smooth plate from the four unlettered perimeter edges."""
    x0, y0, x1, y1 = box
    a = np.asarray(original).astype(np.float64)
    xs = np.arange(x0, x1); ys = np.arange(y0, y1)
    u = ((xs - (x0 - 1)) / (x1 - x0 + 1))[None, :, None]
    v = ((ys - (y0 - 1)) / (y1 - y0 + 1))[:, None, None]
    top, bottom = a[y0 - 1, x0:x1, :3][None], a[y1, x0:x1, :3][None]
    left, right = a[y0:y1, x0 - 1, :3][:, None], a[y0:y1, x1, :3][:, None]
    corners = ((1-u)*(1-v)*a[y0-1,x0-1,:3] + u*(1-v)*a[y0-1,x1,:3]
               + (1-u)*v*a[y1,x0-1,:3] + u*v*a[y1,x1,:3])
    patch = (1-v)*top + v*bottom + (1-u)*left + u*right - corners
    b = a.astype(np.uint8)
    b[y0:y1,x0:x1,:3] = np.clip(np.round(patch), 0, 255).astype(np.uint8)
    return Image.fromarray(b)


def lettering(text, role, size, max_size, fill, stroke, outline, gradient=None):
    face = ImageFont.truetype(str(FONTS[role]), round(size*SCALE))
    mask = Image.new('L', (max_size[0]*SCALE*3, max_size[1]*SCALE*3))
    draw = ImageDraw.Draw(mask)
    bounds = draw.textbbox((0,0), text, font=face, stroke_width=round(stroke*SCALE))
    pos = (8*SCALE-bounds[0], 8*SCALE-bounds[1])
    draw.text(pos, text, font=face, fill=255, stroke_width=round(stroke*SCALE), stroke_fill=255)
    crop = mask.getbbox()
    mask = mask.crop(crop)
    inner = Image.new('L', (max_size[0]*SCALE*3, max_size[1]*SCALE*3))
    ImageDraw.Draw(inner).text(pos, text, font=face, fill=255)
    inner = inner.crop(crop)
    layer = Image.new('RGBA', mask.size, outline); layer.putalpha(mask)
    if gradient:
        top, bottom = np.array(gradient[0]), np.array(gradient[1])
        ink_box = inner.getbbox()
        t = np.clip((np.arange(mask.height)-ink_box[1])/max(1,ink_box[3]-ink_box[1]-1),0,1)
        rgb = np.round(top[None,:]*(1-t[:,None])+bottom[None,:]*t[:,None]).astype(np.uint8)
        colored = Image.fromarray(np.broadcast_to(rgb[:,None,:],(mask.height,mask.width,3)).copy()).convert('RGBA')
    else:
        colored = Image.new('RGBA', mask.size, fill)
    colored.putalpha(inner); layer.alpha_composite(colored)
    # Fit the one long footer label horizontally while retaining its ink height.
    natural = (layer.width/SCALE, layer.height/SCALE)
    width = min(round(natural[0]), max_size[0]); height = min(round(natural[1]), max_size[1])
    layer = layer.resize((width,height),Image.Resampling.LANCZOS)
    return layer, {'font_size':size,'supersampling':SCALE,'natural_ink_size':natural,
                   'rendered_ink_size':[width,height],'horizontal_scale':round(width/natural[0],4),
                   'stroke_pixels':stroke,'fill':fill,'outline':outline,'gradient':gradient}


def centered(base, label, box):
    x0,y0,x1,y1=box
    x=x0+round((x1-x0-label.width)/2); y=y0+round((y1-y0-label.height)/2)
    base.alpha_composite(label,(x,y))
    return [x,y,x+label.width,y+label.height]


def source_canvas(db, entry, pixels):
    pixel, raw = db.execute('select pixel,details from decoded where id=?',(entry['source_original_id'],)).fetchone()
    meta=json.loads(raw)
    crop=Image.open(pixels/(pixel+'.png')).convert('RGBA')
    if digest(crop.width.to_bytes(4,'big')+crop.height.to_bytes(4,'big')+crop.tobytes()) != pixel:
        raise ValueError('Original pixel digest mismatch: '+entry['id'])
    canvas=Image.new('RGBA',(entry['width'],entry['height']))
    off=meta['texture_rect_offset']
    offset=(round(off['x']),canvas.height-round(off['y'])-crop.height)
    canvas.paste(crop,offset)
    return canvas, {'pixel_sha256':pixel,'trim_offset_rounded':list(offset),'geometry':meta}


def render(entry, original):
    name=entry['id']; size=original.size
    if name.startswith('Footer_'):
        output=Image.new('RGBA',size); box=(0,0,*size)
        text, recipe=lettering(entry['ko'],'decorative',38,(size[0]-4,42),
                               '#5a554f',2,'#fffdf5')
        placement=centered(output,text,(2,1,size[0]-2,47))
        method='Actual Maple Bold, transparent lettering; original canvas retained.'
    elif name=='Common_FontImageReceived':
        box=(21,0,140,52);output=original.copy();output.paste((0,0,0,0),box)
        # The Japanese glyph outlines also closed the ribbon ends. Rebuild
        # these two inner seams within the cleared area so no cut edge floats.
        seams=Image.new('RGBA',(119*SCALE,52*SCALE))
        seam_draw=ImageDraw.Draw(seams)
        seam_draw.rounded_rectangle((0,3*SCALE,3*SCALE,48*SCALE),radius=SCALE,fill='#3c3228')
        seam_draw.rounded_rectangle((116*SCALE,3*SCALE,119*SCALE,48*SCALE),radius=SCALE,fill='#3c3228')
        output.alpha_composite(seams.resize((119,52),Image.Resampling.LANCZOS),(21,0))
        text,recipe=lettering(entry['ko'],'general_ui',36,(119,42),'#ffd08a',3,'#3c3228',
                              gradient=((255,228,163),(255,178,97)))
        placement=centered(output,text,(21,2,140,48))
        method='Original side ornaments retained; inner ribbon seams reconstructed; central JP lettering replaced with gold RHR Bold.'
    elif name=='Shop_ImageSpeechbubble1':
        box=(20,15,155,51);output=coons_background(original,box)
        text,recipe=lettering(entry['ko'],'general_ui',25,(132,32),'#080705',2,'#fffef2')
        placement=centered(output,text,(21,16,154,50));output.putalpha(original.getchannel('A'))
        method='Text-occluded cream plate reconstructed from its perimeter; bubble silhouette and alpha retained.'
    elif name=='Unitlist_BtnSortOff':
        box=(23,5,252,42);output=coons_background(original,box)
        text,recipe=lettering('정렬/필터','general_ui',27,(220,33),'#5a554f',2,'#fffdf5')
        placement=centered(output,text,(25,6,250,41));output.putalpha(original.getchannel('A'))
        method='JP plate reconstructed from its perimeter; OFF block, arrows, frame and alpha retained.'
    else:
        raise ValueError('Not in approved first-ten scope: '+name)
    a=np.asarray(original);b=np.asarray(output)
    changed=np.any(a!=b,axis=2)
    allowed=np.zeros(changed.shape,dtype=bool);x0,y0,x1,y1=box;allowed[y0:y1,x0:x1]=True
    if np.any(changed & ~allowed):raise ValueError('Pixels changed outside approved rectangle: '+name)
    if any(v<0 for v in placement[:2]) or placement[2]>size[0] or placement[3]>size[1]:raise ValueError('Clipped label')
    mask=Image.fromarray((allowed*255).astype(np.uint8))
    proof={'edit_box':list(box),'changed_pixels':int(changed.sum()),'outside_edit_box_rgba_unchanged':True,
           'whole_alpha_unchanged':bool(np.array_equal(a[:,:,3],b[:,:,3])),
           'placement':placement,'method':method,'recipe':recipe}
    return output,mask,proof


def comparison(entries,out,subtitle='확대 2배 · 메이플스토리 Bold / RHR Bold · 게임 적용 전'):
    font=ImageFont.truetype(str(FONTS['general_ui']),21)
    small=ImageFont.truetype(str(FONTS['general_ui']),15)
    sheet=Image.new('RGB',(1640,2000),'#202830');d=ImageDraw.Draw(sheet)
    d.text((24,16),'몬타디 UI 이미지 10개 · 원본 / 한국어 제작본',font=font,fill='white')
    d.text((24,48),subtitle,font=small,fill='#b8c5d1')
    d.text((24,80),'원본',font=small,fill='#d5dfeb');d.text((830,80),'한국어',font=small,fill='#d5dfeb')
    y=110
    for e in entries:
        d.text((24,y),e['id']+'  |  '+e['ko'],font=small,fill='#c9d5e0');y+=25
        height=max(e['height']*2,104)
        for left,folder in [(24,'original'),(830,'png')]:
            im=Image.open(out/folder/(e['id']+'.png')).convert('RGBA')
            bg=Image.new('RGBA',im.size,'#bec5cb');brush=ImageDraw.Draw(bg)
            for yy in range(0,im.height,8):
                for xx in range(0,im.width,8):
                    if (xx//8+yy//8)%2:brush.rectangle((xx,yy,xx+7,yy+7),fill='#e0e4e7')
            bg.alpha_composite(im)
            sheet.paste(bg.resize((im.width*2,im.height*2),Image.Resampling.NEAREST),(left,y))
        y+=height+21
    sheet=sheet.crop((0,0,1640,y))
    sheet.save(out/'comparison.png')
    sheet.resize((984,round(y*0.6)),Image.Resampling.LANCZOS).save(out/'comparison-preview.png')


def build(out):
    out=out.resolve()
    if not out.is_relative_to(ROOT/'work/images/first10'):raise ValueError('Output must stay in first10 work folder')
    for role,path in FONTS.items():
        if digest(path.read_bytes())!=FONT_HASHES[role]:raise ValueError('Font file changed: '+role)
    draft=json.loads((ROOT/'work/images/first10/draft.json').read_text(encoding='utf-8'))
    if len(draft['entries'])!=10:raise ValueError('Expected ten approved targets')
    db=sqlite3.connect(ROOT/'work/images/20261028/catalog.sqlite')
    for folder in ['png','original','masks']:(out/folder).mkdir(parents=True,exist_ok=True)
    records=[]
    for entry in draft['entries']:
        original,source=source_canvas(db,entry,ROOT/'work/images/20261028/pixels')
        original.save(out/'original'/(entry['id']+'.png'))
        result,mask,proof=render(entry,original)
        target=out/'png'/(entry['id']+'.png');result.save(target)
        mask.save(out/'masks'/(entry['id']+'.png'))
        records.append({'id':entry['id'],'jp':entry['jp'],'ko':entry['ko'],'font_role':entry['font_role'],
                        'source_original_id':entry['source_original_id'],'source':source,'proof':proof,
                        'width':result.width,'height':result.height,'output_sha256':digest(target.read_bytes()),
                        'file':'png/'+target.name,'graphics_status':'rendered','visual_review':'pending','runtime_status':'not_tested'})
    comparison(draft['entries'],out)
    receipt={'schema':'monmusu-first10-artwork-v1','method':'user-approved deterministic font rendering and bounded background repair',
             'font_files':{k:str(v) for k,v in FONTS.items()},'font_sha256':FONT_HASHES,'renderer_sha256':digest(Path(__file__).read_bytes()),
             'policy_sha256':digest((ROOT/'HOLD_POLICY.md').read_bytes()),'game_installation':'NOT_RUN','entries':records}
    (out/'receipt.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'generated':len(records),'out':str(out)},ensure_ascii=False))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out',type=Path,default=ROOT/'work/images/first10/v1')
    build(parser.parse_args().out)
