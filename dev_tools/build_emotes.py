"""Build the emote catalog shipped with the add-on (finals_texturer/data/emotes.json) from the game files.

    1. dotnet run --project dev_tools/shader_extract -c Release -- <dump dir> --dump \
           Discovery/Content/Discovery/DataAssets/Emotes --names DA_          (env vars as for ShaderExtract)
    2. finals_texturer/bin/exporter/ft_exporter.exe list Discovery/Content > <list.jsonl>
    3. python -I dev_tools/build_emotes.py <dump dir> <list.jsonl> [<out file>]

An emote is a folder under DataAssets/Emotes with its UI data (name, description, icon) and rarity. The game doesn't
store which animation an emote plays in those assets (EmoteAnimSequence is empty for almost all), so the clips are
found the way the animation set is named: AnimationDatabase/Frontend/Emotes/HM_Frontend_Emotes_A_<Emote>_<NN> are the
character's clips and ..._A_<Emote>_<Prop>_<NN> the props' (a teddy bear, a notepad, wings). Variants share their
base emote's clips (AcePilotGold -> AcePilot, CountryFlag_France -> CountryFlag, Disco_02 -> Disco); a spelling slip
in the files (Ceasar / Caesar, Devourer / Devouer) is matched by similarity. Props are the static meshes in
Items/Emotes/<Emote>_NN_Emote.

Output: {"version", "emotes": [{id, name, desc, rarity, dev, icon, clips: [{name, path}], prop_clips: [{name, path}],
props: [{name, path}]}], "props": [{id, name, meshes: [{name, path}]}]}; all paths are game paths relative to an FModel Exports folder, without extension.
"""
import difflib
import json
import os
import re
import sys

GAME = "Discovery/Content/"
# emotes whose animation carries a different name in the game's files
ALIAS = {"Celebrate": "Salute", "TakePicture": "TakeAPhoto"}
VARIANT = re.compile(r"(Gold|Silver|Bronze|Platinum|Diamond|Ruby|Emerald|Alt|Variant|Light|Heavy)$", re.I)


def prop_clip_name(key, base):
    """'kissthering_king_00' -> 'King' (clips named after a character or prop, not just numbered)."""
    m = re.fullmatch(re.escape((base or "").lower()) + r"_([a-z]+)_\d+", key)
    return m.group(1).capitalize() if m else ""


def pretty(ident):
    s = re.sub(r"[_]+", " ", ident)
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", s).strip()


def read(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def game_path(object_path):
    """'/Game/Discovery/X/Y.Y' -> 'Discovery/Content/Discovery/X/Y'."""
    p = object_path.split(".")[0]
    return GAME + p[len("/Game/"):] if p.startswith("/Game/") else p


def ui_data(folder, only=None):
    """(name, description, icon game path) of the emote folder's UI meta data, or ("", "", "").
    `only`: the file name to read when the folder holds several emotes (the in-game ones)."""
    for fn in sorted(os.listdir(folder)):
        if fn.startswith("DA_UIMetaData_") and fn.endswith(".json") and (only is None or fn == only):
            for o in read(os.path.join(folder, fn)):
                p = o.get("Properties", {})
                if "PrettyName" in p:
                    t = lambda k: (p.get(k) or {}).get("LocalizedString") or (p.get(k) or {}).get("SourceString") or ""
                    img = (p.get("Image") or {}).get("AssetPathName", "")
                    return t("PrettyName"), t("Description"), game_path(img) if img and img != "None" else ""
    return "", "", ""


def emote_data(folder, only=None):
    """Rarity, developer-only flag of the folder's DA_Emote."""
    for fn in sorted(os.listdir(folder)):
        if fn.startswith(("DA_Emote_", "DA_InGameEmote_")) and fn.endswith(".json") and (only is None or fn == only):
            for o in read(os.path.join(folder, fn)):
                p = o.get("Properties", {})
                if "Rarity" in p or "LightPlayRate" in p:
                    rarity = str(p.get("Rarity", "")).split("::")[-1]
                    dev = str(p.get("DevelopmentAvailability", "")).endswith("DeveloperOnly")
                    return rarity, dev
    return "", False


def main(dump, listing, out):
    paths = []
    with open(listing, encoding="utf-8") as fh:
        for line in fh:
            if '"path"' in line:
                try:
                    paths.append(json.loads(line)["path"])
                except (ValueError, KeyError):
                    pass
    paths = [p[:-len(".uasset")] if p.endswith(".uasset") else p for p in paths]
    clips = {}                                    # normalised "<emote>_<NN>" or "<emote>_<prop>_<NN>" -> game path
    for p in paths:
        if "/AnimationDatabase/" not in p or "/Emotes/" not in p:
            continue
        m = re.match(r"HM_Fron[tT][eE]nd_Emotes_A_(.+)$", p.rsplit("/", 1)[-1], re.I)
        if m:
            clips[m.group(1).lower()] = p
    prop_folders = sorted({p.split("/")[5] for p in paths if p.startswith(GAME + "Discovery/Items/Emotes/")
                           and len(p.split("/")) > 6})
    root = os.path.join(dump, *(GAME + "Discovery/DataAssets/Emotes").split("/"))
    ids = sorted(d for d in os.listdir(root) if d != "InGame" and os.path.isdir(os.path.join(root, d)))
    ingame_dir = os.path.join(root, "InGame")
    ingame = sorted(re.sub(r"^DA_InGameEmote_|\.json$", "", f) for f in os.listdir(ingame_dir)
                    if f.startswith("DA_InGameEmote_")) if os.path.isdir(ingame_dir) else []
    entries = [(i, os.path.join(root, i), None, None, "Emote") for i in ids]
    entries += [(i, ingame_dir, f"DA_UIMetaData_InGameEmote_{i}.json", f"DA_InGameEmote_{i}.json", "In-game")
                for i in ingame if i.lower() not in {x.lower() for x in ids}]
    keys = sorted(clips)

    def bases(i):
        out_ = [i]
        stripped = re.sub(r"_\d+$", "", i)
        out_.append(stripped)
        v = VARIANT.sub("", stripped)
        out_.append(v)
        out_.append(re.sub(r"_?(S\d+|\d{2})$", "", v))
        out_.append(i.split("_")[0])
        return [b for n, b in enumerate(out_) if b and b not in out_[:n]]

    def body_clips(b):
        return sorted(k for k in keys if re.fullmatch(re.escape(b.lower()) + r"_\d+", k))

    def prop_clips(b):
        return sorted(k for k in keys if re.fullmatch(re.escape(b.lower()) + r"_[a-z]+_\d+", k))

    bases_all = {re.sub(r"_\d+$", "", k) for k in keys if re.search(r"_\d+$", k)}
    emotes, nomatch = [], []
    for i, folder, ui_file, da_file, group in entries:
        name, desc, icon = ui_data(folder, ui_file)
        rarity, dev = emote_data(folder, da_file)
        chosen = None
        for b in ([ALIAS[i]] if i in ALIAS else []) + bases(i):
            if body_clips(b):
                chosen = b
                break
        if chosen is None:                         # spelling slips in the game's own names
            close = difflib.get_close_matches(i.lower(), sorted(bases_all), n=1, cutoff=0.86)
            if close and body_clips(close[0]):
                chosen = close[0]
        body = body_clips(chosen) if chosen else []
        props = prop_clips(chosen) if chosen else []
        if not body:                               # e.g. KissTheRing: one clip per character (_King_00, _Serv_00)
            body = prop_clips(i)
            props = []
            chosen = i if body else chosen
        if not body:
            nomatch.append(i)
        # which numbered clip an emote like Disco_02 asks for goes first
        want = re.search(r"_(\d+)$", i)
        if want and body:
            body.sort(key=lambda k: not k.endswith("_" + want.group(1)))
        pf = [f for f in prop_folders if f.lower().startswith(i.lower() + "_") or f.lower() == i.lower() + "_emote"]
        if not pf and chosen:
            pf = [f for f in prop_folders if f.lower().startswith(chosen.lower() + "_")]
        meshes = []
        for f in pf:
            base = f"{GAME}Discovery/Items/Emotes/{f}/"
            for p in paths:
                if p.startswith(base) and re.match(r"(SM|SK)_", p.rsplit("/", 1)[-1]) \
                        and not p.endswith(("_Anim", "_Skeleton", "_PhysicsAsset")):
                    meshes.append({"name": pretty(p.rsplit("/", 1)[-1].split("_", 1)[1]), "path": p})
        name = (name or pretty(i)).replace("{0}", pretty(i.split("_", 1)[-1]))     # "Flag Wave: {0}" -> "...: France"
        emotes.append({
            "id": i, "group": group, "name": name, "desc": desc, "rarity": rarity, "dev": dev,
            "icon": icon,
            "clips": [{"name": (f"Clip {n + 1}" if re.fullmatch(r".+_\d+", k) and not prop_clip_name(k, chosen)
                                else prop_clip_name(k, chosen) or f"Clip {n + 1}"), "path": clips[k]}
                      for n, k in enumerate(body)],
            "prop_clips": [{"name": pretty(k[len(chosen) + 1:].rsplit("_", 1)[0]) + f" {k.rsplit('_', 1)[1]}",
                            "path": clips[k]} for k in props],
            "props": meshes,
        })
    emotes.sort(key=lambda e: e["name"].lower())
    # every emote prop folder, whichever emote uses it (the game's data doesn't say which does)
    props = []
    for f in prop_folders:
        base = f"{GAME}Discovery/Items/Emotes/{f}/"
        meshes = [{"name": pretty(p.rsplit("/", 1)[-1].split("_", 1)[1]), "path": p} for p in paths
                  if p.startswith(base) and re.match(r"(SM|SK)_", p.rsplit("/", 1)[-1])
                  and not p.endswith(("_Anim", "_Skeleton", "_PhysicsAsset")) and "/" not in p[len(base):]]
        if meshes:
            title = pretty(re.sub(r"_?Emote$", "", f, flags=re.I))
            props.append({"id": f, "name": title, "meshes": meshes})
    props.sort(key=lambda x: x["name"].lower())
    with open(out, "w", encoding="utf-8") as fh:
        json.dump({"version": 2, "emotes": emotes, "props": props}, fh, separators=(",", ":"), ensure_ascii=False)
    print(f"{len(props)} prop folders with meshes")
    print(f"{len(emotes)} emotes, {sum(1 for e in emotes if e['clips'])} with clips, "
          f"{sum(1 for e in emotes if e['props'])} with props; no clips: {nomatch}")
    used = {c["path"] for e in emotes for c in e["clips"] + e["prop_clips"]}
    print(f"{len(used)} of {len(clips)} animation assets used; unused: "
          f"{sorted(k for k, v in clips.items() if v not in used)[:30]}")


if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    main(sys.argv[1], sys.argv[2],
         sys.argv[3] if len(sys.argv) > 3 else os.path.join(here, "..", "finals_texturer", "data", "emotes.json"))
