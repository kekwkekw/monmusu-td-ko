"""Offscreen D3D11 texture hashes for one device. Never touches the running game.

From an x64 VS developer prompt, inside an isolated output folder:
  cl /std:c++17 /EHsc /O2 /LD /MT PATH/TO/image_texture_d3d11.cpp /link d3d11.lib d3dcompiler.lib dxgi.lib
Use --dll to point at this local build. Requires the companion CPU evidence, original
crawl, UnityPy and Pillow. The optional Unity sample check only covers the recorded
32 by 16 grid, not every pixel or every possible device.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import ctypes as ct
import gc
import json
from pathlib import Path

from image_texture_evidence import (
    fingerprint, open_bundle, read, sample_difference, sha, visible_hash, write,
)


def check(hr):
    if hr < 0:
        raise OSError(f'D3D11 HRESULT 0x{hr & 0xffffffff:08x}')


class D3D11Decoder:
    """Hardware only. Create and use on one thread."""
    def __init__(self, path, vendor_id=0):
        self.lib=ct.CDLL(str(Path(path).resolve(strict=True)))
        ptr=ct.c_void_p
        self.lib.create_decoder.argtypes=[ct.POINTER(ptr),ct.c_wchar_p,ct.POINTER(ct.c_uint),
                                            ct.POINTER(ct.c_uint),ct.POINTER(ct.c_uint64)]
        self.lib.read_texture.argtypes=[ptr,ct.c_uint,ct.c_uint,ct.c_int,ct.c_char_p,
                                       ct.c_size_t,ptr,ct.c_size_t]
        self.lib.close_decoder.argtypes=[ptr]
        self.lib.close_decoder.restype=None
        self.device=ptr()
        name=ct.create_unicode_buffer(128)
        vendor,device,version=ct.c_uint(vendor_id),ct.c_uint(),ct.c_uint64()
        check(self.lib.create_decoder(ct.byref(self.device),name,ct.byref(vendor),
                                      ct.byref(device),ct.byref(version)))
        self.adapter=dict(description=name.value,vendor_id=vendor.value,device_id=device.value,
                          driver='.'.join(str((version.value>>s)&65535) for s in (48,32,16,0)))
        if vendor_id and vendor.value!=vendor_id:
            self.close()
            raise RuntimeError('Expected adapter not selected')

    def decode(self,raw,width,height,format_id):
        from PIL import Image
        if not self.device or not (0<width<=16384 and 0<height<=16384):
            raise ValueError('Decoder closed or invalid Texture2D dimensions')
        raw=bytes(raw)
        out=ct.create_string_buffer(width*height*4)
        check(self.lib.read_texture(self.device,width,height,format_id,raw,len(raw),out,len(out)))
        # .resS stores Unity's bottom row first. Raw HLSL Load leaves rows unchanged.
        return Image.frombytes('RGBA',(width,height),out.raw,'raw','RGBA',0,-1)

    def close(self):
        if self.device:
            self.lib.close_decoder(self.device)
            self.device=None

    def __enter__(self):
        return self

    def __exit__(self,*args):
        self.close()


def gpu_report(evidence,sprite_map,bundles,dll,out,unity_samples=None,vendor_id=0):
    doc=read(evidence)
    sm=read(sprite_map)
    if sm['catalog_sha256']!=doc['catalog_sha256']:
        raise ValueError('Mismatched source catalog')
    # CPU evidence already checked every source. Reuse exact identities only.
    representatives={}
    def identity(rec):
        return (rec['format_id'],rec['width'],rec['height'],rec['mip_count'],rec['raw_sha256'])
    for rec in doc['sources'].values():
        representatives.setdefault(identity(rec),rec)
    requests=defaultdict(list)
    for rec in representatives.values():
        requests[rec['bundle_sha256']].append(rec)
    samples=defaultdict(list)
    if unity_samples:
        for s in read(unity_samples/'dxt-evidence.json'):
            samples[s['original']].append(s)
    comparisons=[]
    by_raw={}
    with D3D11Decoder(dll,vendor_id) as gpu:
        print(gpu.adapter,flush=True)
        for n,(bundle,items) in enumerate(sorted(requests.items()),1):
            original=doc['bundles'][bundle][0]
            env,_=open_bundle(bundles/original['file'],bundle)
            objs={(o.assets_file.name,str(o.path_id)):o for o in env.objects if o.type.name=='Texture2D'}
            for rec in items:
                tex=objs[rec['serialized_file'],rec['path_id']].read()
                payload=tex.get_image_data()
                if sha(payload)!=rec['raw_sha256']:
                    raise ValueError('Original payload changed')
                im=gpu.decode(payload,rec['width'],rec['height'],rec['format_id'])
                digest=visible_hash(im)
                if rec['format']=='RGBA32' and digest!=rec['rgba_sha256']:
                    raise ValueError(f'Uncompressed texture failed exact comparison {rec["name"]}')
                sample=fingerprint(im)
                by_raw[identity(rec)]=dict(rgba_sha256=digest,sample_sha256=sha(sample),
                                            unitypy_exact=digest==rec['rgba_sha256'])
                for s in samples[rec['inventory_pixel']]:
                    filename=s['texture']+'-'+s['signature']+'.bin'
                    reference=(unity_samples/filename).read_bytes()
                    comparisons.append(dict(file=filename,inventory_pixel=rec['inventory_pixel'],
                        prior_cpu_peak=max(s['raw_maxima']),gpu=sample_difference(reference,sample)))
            if n%50==0:
                gc.collect()
                print(n,'/',len(requests),len(by_raw),'textures',flush=True)
        adapter=gpu.adapter
    sources={sid:by_raw[identity(rec)] for sid,rec in doc['sources'].items()}
    def rules(records):
        result={}
        for key,rule in records.items():
            ids=rule.get('texture_source_ids',rule['source_ids'])
            hashes=sorted({sources[i]['rgba_sha256'] for i in ids})
            result[key]=dict(rgba_sha256=hashes,unitypy_exact=hashes==rule['rgba_sha256'])
        return result
    textures,sprites=rules(doc['entries']),rules(sm['entries'])
    device=dict(schema='monmusu-texture-d3d11-v1',catalog_sha256=doc['catalog_sha256'],
                evidence_sha256=sha(evidence.read_bytes()),sprite_map_sha256=sha(sprite_map.read_bytes()),
                shader_dll_sha256=sha(dll.read_bytes()),adapter=adapter,rgba_layout=doc['rgba_layout'],
                decode='D3D11 hardware BC1/BC3/RGBA8 UNORM Texture2D.Load mip 0 to RGBA8 UNORM')
    summary=dict(unique_inputs=len(by_raw),unique_hashes=len({s['rgba_sha256'] for s in sources.values()}),
                 rules=len(textures),sprites=len(sprites),
                 exact_texture_rules=sum(s['unitypy_exact'] for s in textures.values()),
                 exact_sprite_rules=sum(s['unitypy_exact'] for s in sprites.values()),
                 unique_inputs_by_format=Counter(r['format']for r in representatives.values()),
                 exact_inputs_by_format=Counter(r['format']for k,r in representatives.items()
                                                if by_raw[k]['unitypy_exact']),
                 old_32x16_requested=sum(map(len,samples.values())),
                 old_32x16_found=len(comparisons),
                 old_32x16_exact=sum(v['gpu']['peak']==0 for v in comparisons))
    lookup={}
    for key,res in by_raw.items():
        if lookup.setdefault(key[-1],res['rgba_sha256'])!=res['rgba_sha256']:
            raise ValueError('Same raw bytes used with different decoding geometry')
    write(out,dict(device,summary=summary,entries=textures,sprites=sprites,sources=sources,by_raw=lookup,
                   sample_comparisons=comparisons))
    print(json.dumps(summary,ensure_ascii=False))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for field in ('evidence','sprite-map','bundles','dll','out'):
        parser.add_argument('--'+field,type=Path,required=True)
    parser.add_argument('--unity-samples',type=Path)
    parser.add_argument('--vendor-id',type=lambda v:int(v,0),default=0,
                        help='PCI vendor ID, e.g. 0x10de, 0x8086. Defaults to the hardware selected by D3D11.')
    gpu_report(**vars(parser.parse_args()))
