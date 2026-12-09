"""Build finals_texturer/data/team_extras.json: the esports team bundle items that aren't clothing or weapon
skins (gadget skins, charms, sprays, weapon stickers, player card backgrounds, club logos, emotes).

    blender -b --factory-startup -P dev_tools/build_team_extras.py -- <Exports root>

Walks the exported data assets (export them first: `ft_exporter export` of the game's esports items), keeps
those that belong to a team (finals_texturer.teams.team_of) and writes
  {"version": 1, "items": [{"team", "kind", "name", "da", "image", "season"}]}
da / image are game paths without extension ('Discovery/Content/Discovery/...'). Regenerate after game updates.
"""
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
OUT = os.path.join(HERE, "..", "finals_texturer", "data", "team_extras.json")
KINDS = (("Items/Gadgets", "gadget"), ("Items/Charms", "charm"), ("Items/Sprays", "spray"),
         ("Items/WeaponStickers", "sticker"), ("Items/PlayerCards", "playercard"),
         ("Items/Clans/Logos", "logo"), ("DataAssets/Emotes", "emote"))


def _text(v):
    if isinstance(v, dict):
        return v.get("LocalizedString") or v.get("SourceString") or v.get("CultureInvariantString") or ""
    return v if isinstance(v, str) else ""


def _game(p):
    """'/Game/Discovery/X/Y.Y' -> 'Discovery/Content/Discovery/X/Y'"""
    p = (p or "").split(".")[0]
    return "Discovery/Content/" + p[len("/Game/"):] if p.startswith("/Game/") else p


def main(root):
    from finals_texturer import teams
    base = os.path.join(root, "Discovery", "Content", "Discovery")
    items = []
    for sub, kind in KINDS:
        for dp, _d, fs in os.walk(os.path.join(base, *sub.split("/"))):
            for f in sorted(fs):
                if not (f.startswith("DA_") and f.endswith(".json")) or f.startswith(("DA_Persistence", "DA_MetaData", "DA_UIMetaData")) or "VisualOverride" in f:
                    continue
                rel = os.path.relpath(os.path.join(dp, f), base).replace("\\", "/")
                key = teams.team_of(rel)
                if not key or key == teams.LEAGUE:
                    continue
                if kind == "gadget" and "/Skins/" not in rel:
                    continue                               # the gadget itself, not a skin
                name, image = "", ""
                for mf in sorted(os.listdir(dp)):
                    if mf.startswith(("DA_UIMetaData", "DA_MetaData")) and mf.endswith(".json"):
                        try:
                            pr = (json.load(open(os.path.join(dp, mf), encoding="utf-8"))[0].get("Properties") or {})
                        except (OSError, ValueError, IndexError):
                            continue
                        name = name or _text(pr.get("ItemName")) or _text(pr.get("PrettyName"))
                        im = pr.get("Image") or pr.get("Icon") or {}
                        image = image or _game(im.get("AssetPathName") if isinstance(im, dict) else "")
                if not name or re.fullmatch(r"[A-Za-z0-9_]+", name) and "_" in name:
                    team = teams.team_name(key)
                    what = {"gadget": rel.split("/")[2].replace("_01", "").replace("_", " ") + " skin", "charm": "Charm",
                            "spray": "Spray", "sticker": "Weapon sticker", "playercard": "Player card",
                            "logo": "Club logo", "emote": "Emote"}[kind]
                    name = f"{team} {what}"
                season = "2026" if re.search(r"2026|26(?!\d)|TGM26", rel) else ""
                items.append({"team": key, "kind": kind, "name": name, "da": rel[:-5].join(["Discovery/Content/Discovery/", ""]),
                              "image": image, "season": season})
    # one entry per (team, kind, name, da)
    seen, out = set(), []
    for it in items:
        k = it["da"]
        if k not in seen:
            seen.add(k)
            out.append(it)
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump({"version": 1, "generated": time.strftime("%Y-%m-%d"), "items": out}, fh, separators=(",", ":"))
    from collections import Counter
    print("EXTRAS", len(out), dict(Counter(i["kind"] for i in out)), "teams:", len({i["team"] for i in out}))


if __name__ == "__main__":
    main((sys.argv[sys.argv.index("--") + 1:] or sys.argv[1:])[0])
