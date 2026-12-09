"""Add items that are newer than the shipped name list (data/names.json.gz) to it, from an Exports folder.

    blender -b --factory-startup -P dev_tools/add_new_items.py -- <Exports root>

Clothing / outfits: every library entry scanned from the export whose skin file isn't in the shipped list
(entries without an in-game name get "<TEAM> <part>" for esports items, else they're found by file name).
Weapons: every skin file on disk under a shipped weapon's Skins folder that the list doesn't have.
Idempotent. The proper fix is rebuilding the list from a game dump (shader_extract/build_names.py).
"""
import gzip
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
DATA = os.path.join(HERE, "..", "finals_texturer", "data", "names.json.gz")

PART = {"BodyUpper": "Jersey", "Shoes": "Boots", "Hands": "Gloves", "BodyLower": "Pants", "Facewear": "Mask",
        "BackLowerRight": "Backpack", "VisualEffects": "VFX", "Eyes": "Eyes", "Eyewear": "Visor",
        "Headwear": "Headwear", "TorsoUpperLeft": "Sidearm"}


def main(root):
    from finals_texturer import library, teams, weapons as W
    data = json.load(gzip.open(DATA, "rt", encoding="utf-8"))
    have = {(e.get("da") or "").replace("\\", "/").lower() for e in data["clothing"]}
    lib = library.scan(root)
    added_c = 0
    for e in lib["entries"]:
        da = (e.get("da") or "").replace("\\", "/").lower()
        if (da and da in have) or (not da and e["kind"] == "outfit" and any(
                x.get("folder") == e.get("folder") for x in data["clothing"])):
            continue
        e = {k: v for k, v in e.items() if k not in ("_i",)}
        key = teams.team_of(e.get("folder", ""))
        if not e.get("name") and key and key != teams.LEAGUE:
            team = teams.team_name(key)
            if e["kind"] == "outfit":
                e["name"] = f"{team} Outfit"
            else:
                e["name"] = f"{team} {PART.get(e.get('slot', ''), 'Item')}"
        data["clothing"].append(e)
        added_c += 1
    added_w = 0
    for w in data["weapons"]:
        have_s = {s["path"].replace("\\", "/").lower() for s in w["skins"] if s.get("path")}
        weapon = W.weapon_by_id(root, w["id"])
        if weapon is None or not os.path.isdir(weapon["dir"]):
            continue
        for s in W.skins(root, weapon):
            rel = os.path.relpath(s["path"], root).replace("\\", "/") if s.get("path") and os.path.isabs(s["path"]) else s.get("path", "")
            if not rel or rel.lower() in have_s or s["id"] == "DEFAULT":
                continue
            w["skins"].append({"id": rel, "path": rel, "name": s["name"], "image": s.get("image", ""), "variant": s.get("variant", "")})
            have_s.add(rel.lower())
            added_w += 1
    with gzip.open(DATA, "wt", encoding="utf-8") as fh:
        json.dump(data, fh, separators=(",", ":"))
    print(f"ADDED clothing/outfit entries: {added_c}, weapon skins: {added_w}")


if __name__ == "__main__":
    args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
    main(args[0])
