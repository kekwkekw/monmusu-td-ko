"""Compare Unity sprite canvases against previous and built-in reviewed variants.

The output is evidence for a local catalog build. No edits to inputs or publication.
"""

import argparse
from collections import Counter
import gc
import json
from pathlib import Path
import struct

import image_rebind as ir
import common_policy


def normalized_rgba(im):
    """Top-down RGBA, only absent-alpha RGB is non-semantic."""
    rgba = im.convert("RGBA")
    invisible = rgba.getchannel("A").point([255] + [0] * 255)
    rgba.paste((0, 0, 0, 0), mask=invisible)
    return rgba.tobytes()


def canvas_hash(im):
    return ir.sha(b"monmusu-canvas-v1\0" + struct.pack(">II", *im.size) + normalized_rgba(im))


def geometry(rd, width, height, tw, th):
    rect = rd["textureRect"]
    offset = rd["textureRectOffset"]
    if rd.get("downscaleMultiplier", 1) != 1:
        raise ValueError("Downscaled sprite")
    x, y = round(rect["x"]), round(rect["y"])
    w = round(rect["x"] + rect["width"]) - x
    h = round(rect["y"] + rect["height"]) - y
    flags = rd["settingsRaw"]
    rotation = ((flags >> 2) & 15) if flags & 1 else 0
    if rotation > 4:
        raise ValueError("Unknown packing rotation")
    if min(w, h) < 1 or min(x, y) < 0 or x + w > tw or y + h > th:
        raise ValueError("Invalid packed bounds")
    ox, oy = round(offset["x"]), round(offset["y"])
    cw, ch = (h, w) if rotation == 4 else (w, h)
    if min(ox, oy) < 0 or ox + cw > width or oy + ch > height:
        raise ValueError("Invalid canvas margins")
    return dict(
        x=x,
        y=y,
        w=w,
        h=h,
        offsetX=ox,
        offsetY=oy,
        rotation=rotation,
        margins=[ox, oy, width - ox - cw, height - oy - ch],
        rect_raw=rect,
        offset_raw=offset,
        settings_raw=flags,
    )


def recover(flipped, rd, width, height):
    """Unity supplies a bottom-left origin. Decode the packed and unrotated regions separately."""
    from PIL import Image

    geom = geometry(rd, width, height, *flipped.size)
    x, y, w, h = (geom[k] for k in ("x", "y", "w", "h"))
    packed = flipped.crop((x, y, x + w, y + h)).transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    piece = ir.crop_sprite(flipped, rd)
    canvas = Image.new("RGBA", (width, height))
    canvas.paste(piece, (geom["offsetX"], height - piece.height - geom["offsetY"]))
    geom.update(
        pixel=ir.pixel_hash(piece),
        rgba_sha256=ir.sha(normalized_rgba(packed)),
        canvas_sha256=canvas_hash(canvas),
        alpha_bounds=canvas.getchannel("A").getbbox(),
    )
    return geom, canvas


def inventory(path, atlas_name, out, tag, *, save_canvases=True):
    import UnityPy
    from PIL import Image

    file_sha = ir.sha(path.read_bytes())
    if path.suffix == ".assets":
        env = UnityPy.load(str(path))
    else:
        env = UnityPy.Environment()
        env.load_file(path.read_bytes(), name=path.name)
    objs = list(env.objects)
    (atlas,) = [o for o in objs if o.type.name == "SpriteAtlas" and o.read().m_Name == atlas_name]
    atlas_data = atlas.read_typetree()
    regions = {json.dumps(k, sort_keys=True): v for k, v in atlas_data["m_RenderDataMap"]}
    containers = {}
    logical = path.name
    for o in objs:
        if o.type.name == "AssetBundle":
            bundle = o.read()
            logical = bundle.m_Name
            # UnityPy 1.25 preserves duplicate keys as pairs, 1.10 returns a dict.
            pairs = bundle.m_Container
            for key, info in (pairs.items() if isinstance(pairs, dict) else pairs):
                containers[info.asset.path_id] = key
    tex_by_id = {o.path_id: o for o in objs if o.type.name == "Texture2D"}
    decoded = {}
    items = {}
    if save_canvases:
        (out / tag).mkdir(parents=True, exist_ok=True)
    for obj in objs:
        if obj.type.name != "Sprite":
            continue
        s = obj.read_typetree()
        ptr = s.get("m_SpriteAtlas") or {}
        if ptr.get("m_PathID") != atlas.path_id or ptr.get("m_FileID"):
            continue
        rd = regions[json.dumps(s["m_RenderDataKey"], sort_keys=True)]
        if rd["texture"]["m_FileID"] or (rd.get("alphaTexture") or {}).get("m_PathID"):
            raise ValueError("Unexpected external/split-alpha texture")
        tid = rd["texture"]["m_PathID"]
        if tid not in decoded:
            t = tex_by_id[tid].read()
            # A streamed atlas has an empty inline field. Hash its actual mip chain.
            raw = t.get_image_data()
            if not raw:
                raise ValueError("Empty texture data: " + t.m_Name)
            raw_sha = ir.sha(raw)
            del raw
            flipped = t.image.convert("RGBA").transpose(Image.Transpose.FLIP_TOP_BOTTOM)
            decoded[tid] = (t.m_Name, raw_sha, flipped)
        texture, raw_sha, flipped = decoded[tid]
        name = s["m_Name"]
        if name in items:
            raise ValueError("Multiple sprites with the same name in " + tag + ": " + name)
        width, height = (s["m_Rect"][k] for k in ("width", "height"))
        # Unity serializes these in float32 (e.g. Event's 511.0000305175781).
        if max(abs(width - round(width)), abs(height - round(height))) > 0.0001:
            raise ValueError("Non-integral sprite canvas")
        width, height = round(width), round(height)
        row = dict(
            name=name,
            texture=texture,
            tw=flipped.width,
            th=flipped.height,
            width=width,
            height=height,
            path_id=str(obj.path_id),
            texture_path_id=str(tid),
            atlas_path_id=str(atlas.path_id),
            logical_bundle=logical,
            bundle_sha256=file_sha,
            asset_path=containers.get(obj.path_id),
            raw_sha256=raw_sha,
        )
        try:
            geom, canvas = recover(flipped, rd, width, height)
        except (KeyError, ValueError) as exc:
            row["error"] = str(exc)
        else:
            row.update(geom)
            if save_canvases:
                row["file"] = f"{tag}/{obj.path_id}.png"
                canvas.save(out / row["file"], compress_level=1)
        items[name] = row
    if len(items) != len(atlas_data["m_PackedSprites"]):
        raise ValueError(f"Missing sprites in {tag}")
    ir.write(
        out / (tag + ".json"),
        dict(
            source=str(path),
            atlas=atlas_name,
            logical_bundle=logical,
            bundle_sha256=file_sha,
            entries=list(items.values()),
        ),
    )
    return items


def region_matches(s, row):
    return (s["name"], s["width"], s["height"]) == (row["texture"], row["tw"], row["th"]) and (
        row["rgba_sha256"] in s["rgba_sha256"] and
        s["region"] == [row[k] for k in ("x","y","w","h","offsetX","offsetY","rotation")])


def registered_source(entry, row):
    """An exact, already bound bundle object. Never infer approval from the sprite name."""
    if not row or row.get("error") or not row.get("bundle_sha256") or not row.get("path_id"):
        return None
    suffix = f":{row['bundle_sha256']}:{row['path_id']}"
    return next((s for s in entry["source_textures"] if s.get("region")
                 and s.get("evidence", "").endswith(suffix) and region_matches(s, row)), None)


def matches(entries, row):
    if not row or row.get("error"):
        return []
    ref = dict(name=row["texture"], width=row["tw"], height=row["th"])
    def same(s):
        if any(s.get(k) != v for k, v in ref.items()):
            return False
        if s.get("region") is None:
            return s.get("rgba_sha256") is None
        return region_matches(s, row)
    return [
        e
        for e in entries
        if e["kind"] == "sprite"
        and e["name"] == row["name"]
        and (e["width"], e["height"]) == (row["width"], row["height"])
        and any(same(s) for s in e["source_textures"])
    ]


def eligible(source, target):
    if not source or not target or source.get("error") or target.get("error"):
        return False
    if source.get("asset_path") and target.get("asset_path") and source["asset_path"] != target["asset_path"]:
        return False
    return all(source[k] == target[k] for k in ("name", "width", "height"))


def relation(source, target, prefix, approval, selection):
    """An explicitly reviewed decision is bound to this pair, including the chosen Korean output."""
    if not eligible(source, target) or not selection:
        return "exclude"
    if source["canvas_sha256"] == target["canvas_sha256"]:
        return "exact"
    if (
        approval
        and approval["decision"] in ("same_design", "exclude")
        and approval["origin"] == prefix
        and approval["target"] == target["canvas_sha256"]
        and (approval["source"], approval["approved_png"]) == (source["canvas_sha256"], selection["sha256"])
    ):
        return approval["decision"]
    return "review"


def delta(source, target, out):
    if not eligible(source, target):
        return None
    from PIL import Image, ImageChops, ImageStat

    def rendered(row, bg):
        with Image.open(out / row["file"]) as im:
            return Image.alpha_composite(Image.new("RGBA", im.size, bg), im).convert("RGB")

    diff = ImageChops.lighter(
        *(ImageChops.difference(rendered(source, bg), rendered(target, bg)) for bg in ("black", "white"))
    )
    err = ImageStat.Stat(diff)
    # Inspect small high-contrast edits even on large buttons with a low mean.
    red, green, blue = diff.split()
    mask = ImageChops.lighter(red, ImageChops.lighter(green, blue)).point([0] * 65 + [255] * 191)
    return dict(
        local_change=mask.reduce(8).getextrema()[1] >= 64,
        mean=round(sum(err.mean) / 3, 4),
        peak=max(high for _, high in err.extrema),
        bounds=diff.getbbox(),
        margin_changed=source["margins"] != target["margins"],
    )


def approval_excluded(approval):
    return approval and approval["decision"] == "exclude"


def compare(old, new, builtin, catalog, approvals, out):
    doc = ir.read(catalog)
    entries = doc["entries"]
    pins = common_policy.checked(doc)
    records = []
    (out / "ko").mkdir(exist_ok=True)
    for name in sorted(set(old) | set(new) | set(builtin) | set(pins)):
        variants = {"old": old.get(name), "builtin": builtin.get(name)}
        candidates = {v: matches(entries, r) for v, r in variants.items()}
        target = new.get(name)
        direct = matches(entries, target) if doc.get("schema") == "monmusu-images-v2" else []
        if len(direct) > 1 or (direct and registered_source(direct[0], target)):
            candidates["new"] = direct
        past = (common_policy.historical(entries, target)
                if not direct and doc.get("schema") == "monmusu-images-v2" and
                name not in pins and not approval_excluded(approvals.get(name)) else None)
        if past:
            candidates["history"] = [past]
        if name in pins and not any(candidates.values()):
            candidates["history"] = [e for e in entries if e["id"] == pins[name]["id"]]
        if not any(candidates.values()):
            continue
        row = dict(name=name, old=old.get(name), new=new.get(name), builtin=builtin.get(name))
        statuses = {}
        approval = approvals.get(name)
        for origin, choices in candidates.items():
            e = choices[0] if len(choices) == 1 else None
            row[origin + "_id"] = e["id"] if e else None
            row[origin + "_png"] = e["sha256"] if e else None
            row[origin + "_ko"] = e["ko"] if e else None
            if e:
                if (
                    e["file"] != "images/" + e["sha256"] + ".png"
                    or len(e["sha256"]) != 64
                    or any(c not in "0123456789abcdef" for c in e["sha256"])
                ):
                    raise ValueError("Invalid Korean PNG path: " + name)
                data = (catalog.parent / e["file"]).read_bytes()
                if ir.sha(data) != e["sha256"]:
                    raise ValueError("Korean PNG mismatch: " + name)
                (out / "ko" / (e["sha256"] + ".png")).write_bytes(data)
            if origin in variants:
                row[origin + "_diff"] = delta(variants[origin], row["new"], out)
                statuses[origin] = relation(variants[origin], row["new"], origin, approval, e)
        approved = [k for k, v in statuses.items() if v in ("exact", "same_design")]
        if past:
            choice, decision, reason = "history", "history", "과거 승인 원본과 영역 구조·픽셀 일치"
        elif len(direct) > 1:
            choice, decision, reason = None, "review", "최신 원본의 한글 연결 후보가 여러 개임"
        elif "new" in candidates:
            choice, decision, reason = "new", "registered", "최신 원본 파일·객체·영역·픽셀의 기존 승인 연결 확인"
        elif len({row[k + "_png"] for k in approved}) > 1 or any(len(v) > 1 for v in candidates.values()):
            choice, decision, reason = None, "exclude", "여러 한글 연결 후보"
        elif approved:
            choice = approved[0]
            decision = statuses[choice]
            reason = "투명 RGB 정규화 후 캔버스 일치" if decision == "exact" else approval["reason"]
        elif (
            approval
            and statuses.get(approval["origin"]) == "exclude"
            and eligible(variants[approval["origin"]], row["new"])
        ):
            choice, decision, reason = None, "exclude", approval["reason"]
        else:
            choice = None
            decision = "review" if "review" in statuses.values() else "exclude"
            reason = "원본 대조 필요" if decision == "review" else "원본 누락 또는 캔버스·경로 불일치"
        if name in pins and decision != "registered":
            spec = pins[name]
            # A fixed sprite need not have an exact hash for the previous round either.
            warning = common_policy.watch(row, spec)
            if approval_excluded(approval):
                warning = "수동 제외 확인 필요"
            if warning:
                row["retire_fixed"] = True
                choice, decision, reason = None, "review", warning + " · 고정 연결 보류"
            elif not direct and not any(s["name"] == target["texture"] for e in entries
                                        if e["name"] == name for s in e["source_textures"]):
                # Keep reporting the full before/after pair even if no new binding is needed.
                choice, decision, reason = None, "fixed", "고정 연결 유지 · 신규 픽셀 승인 없음"
                row["fixed_id"] = spec["id"]
        row.update(
            id=row[choice + "_id"] if choice else row["old_id"],
            origin=choice,
            decision=decision,
            reason=reason,
        )
        records.append(row)
    return records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for k in ("old", "builtin", "new", "catalog", "out"):
        parser.add_argument("--" + k, required=True, type=Path)
    parser.add_argument("--atlas", default="Common")
    parser.add_argument("--reviews", type=Path)
    args = parser.parse_args()
    args.out.mkdir(exist_ok=True, parents=True)
    inventories = {}
    for tag in ("old", "new", "builtin"):
        inventories[tag] = inventory(getattr(args, tag), args.atlas, args.out, tag)
        gc.collect()
    approvals = ir.read(args.reviews) if args.reviews else {}
    records = compare(**inventories, catalog=args.catalog, approvals=approvals, out=args.out)
    summary = dict(
        atlas=args.atlas,
        inventory={k: len(v) for k, v in inventories.items()},
        decisions=dict(Counter(r["decision"] for r in records)),
        catalog_sha256=ir.sha(args.catalog.read_bytes()),
    )
    ir.write(args.out / "decisions.json", dict(summary=summary, entries=records))
    from image_atlas_report import render

    render(args.out)
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
