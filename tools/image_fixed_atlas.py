"""Collect verified sprite regions for the versioned Battle, BattleResult and Event atlases."""

import argparse
from collections import Counter
from pathlib import Path

import image_atlas_compare
import image_rebind as ir


def identity(path):
    """Match image_rebind's source IDs, including streamed texture bytes for player assets."""
    file_hash = ir.sha(path.read_bytes())
    stream = path.with_suffix(path.suffix + ".resS")
    if not stream.is_file():
        return file_hash
    return ir.sha(bytes.fromhex(file_hash) + bytes.fromhex(ir.sha(stream.read_bytes())))


def collect(catalog, files, out, pointers=None):
    out.mkdir(parents=True, exist_ok=True)
    rules = ir.read(catalog)["entries"]
    result = {}
    stats = Counter()
    for tag, atlas, path in files:
        digest = identity(path)
        sprites = image_atlas_compare.inventory(path, atlas, out, tag, save_canvases=False)
        for rule in rules:
            source_ids = [s for s in rule["source_ids"] if s.startswith(digest + ":")]
            if not source_ids or rule["kind"] != "sprite":
                continue
            sprite = sprites.get(rule["name"])
            if sprite is None:
                continue
            if sprite.get("error") or (sprite["width"], sprite["height"]) != (rule["width"], rule["height"]):
                raise ValueError("Invalid canvas or region: " + rule["id"])
            if sprite["path_id"] not in {s.split(":", 1)[1].split("_")[-1] for s in source_ids}:
                raise ValueError("Sprite path ID changed: " + rule["id"])
            if not image_atlas_compare.matches([rule], sprite):
                raise ValueError("Unapproved source texture: " + rule["id"])
            if rule["id"] in result:
                raise ValueError("Ambiguous fixed atlas for " + rule["id"])
            result[rule["id"]] = dict(sprite, source_sha256=digest, source_ids=source_ids)
            stats[tag] += 1

    # Standalone range sprites are not SpriteAtlas entries. Only carry over
    # the approved geometry and GPU variants for the exact same source bundle.
    pointer_ids = {}
    digest = identity(pointers) if pointers else None
    for rule in rules:
        if rule["kind"] != "sprite" or rule["name"] not in ("Btl_RangeTarget", "Btl_EnemyRangeTarget"):
            continue
        source, = rule["source_textures"]
        if not source["evidence"].startswith("battle:"):
            continue
        _, _, original, path_id = source["evidence"].split(":")
        if not digest or digest != original or not any(
            key.startswith(digest + ":") and key.endswith("_" + path_id) for key in rule["source_ids"]
        ):
            raise ValueError("Supply current --pointers bundle matching approved source or review changed artwork: " + rule["name"])
        pointer_ids[rule["id"]] = dict(source_sha256=digest, path_id=path_id)
    stats["pointers"] = len(pointer_ids)
    wanted = {
        e["id"]
        for e in rules
        if e["kind"] == "sprite"
        and any(
            t["name"].startswith("sactx-")
            and any("-" + family + "-" in t["name"] for family in ("Battle", "BattleResult", "Event"))
            for t in e["source_textures"]
        )
    }
    if set(result) != wanted:
        raise ValueError(f"Unresolved fixed atlas IDs: {sorted(set(result) ^ wanted)}")
    ir.write(out / "regions.json", dict(catalog_sha256=ir.sha(catalog.read_bytes()), entries=result, pointers=pointer_ids))
    return stats


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for argument in ("catalog", "battle", "battle-result", "event", "builtin", "out"):
        p.add_argument("--" + argument, required=True, type=Path)
    p.add_argument("--pointers", type=Path, help="Current bundle containing btl_rangetarget.prefab")
    args = p.parse_args()
    files = [
        ("battle", "Battle", args.battle),
        ("battle-result", "BattleResult", args.battle_result),
        ("event", "Event", args.event),
        ("builtin", "Battle", args.builtin),
    ]
    print(dict(collect(args.catalog, files, args.out, args.pointers)))


if __name__ == "__main__":
    main()
