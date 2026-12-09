"""Add the gadgets' first-person field of view to data/sights.json ("view"), for First Person's Game view.
Run after build_sights.py, which only covers weapons that have sights.

    python -I dev_tools/add_gadget_views.py <dump root>

<dump root>: FModel-format JSON of Discovery/Content/Discovery/Items.
"""
import glob
import gzip
import json
import os
import sys

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "finals_texturer", "data")


def fov_of(folder):
    """(fov, zoom fov) from the item folder's own ItemAnimationDataAsset, or (None, None)."""
    for f in sorted(glob.glob(os.path.join(folder, "DA_*.json"))):
        with open(f, encoding="utf-8-sig") as fh:
            for e in json.load(fh):
                info = (e.get("Properties") or {}).get("AnimatedItemInfo") or {}
                if e.get("Type") == "ItemAnimationDataAsset" and info.get("FirstPersonMeshesFov"):
                    zoom = info.get("FirstPersonMeshesZoomFov")
                    # a couple of throwables hold values like 2.8, which are no field of view
                    return info["FirstPersonMeshesFov"], zoom if zoom and zoom >= 10 else None
    return None, None


def main(dump):
    with gzip.open(os.path.join(DATA, "names.json.gz"), "rt", encoding="utf-8") as fh:
        gadgets = [w["id"] for w in json.load(fh)["weapons"] if w["category"] == "Gadgets"]
    path = os.path.join(DATA, "sights.json")
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    added = 0
    for wid in gadgets:
        fov, zoom = fov_of(os.path.join(dump, "Discovery", "Content", "Discovery", "Items", *wid.split("/")))
        if fov:
            data["view"][wid] = {"fov": fov, "zoom_fov": zoom, "overrides": {}}
            added += 1
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=0, ensure_ascii=False)          # as build_sights.py writes it
    print(f"view data for {added} of {len(gadgets)} gadgets")


if __name__ == "__main__":
    main(sys.argv[1])
