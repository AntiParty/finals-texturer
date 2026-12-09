"""Build the lobby catalog shipped with the add-on (finals_texturer/data/lobby.json) from a map_export run.

The lobby is the home screen's stage: THE FINALS' main menu streams in sublevels; the ones that make the current
(season 12) home screen are CharacterSelection_Environment (the stage floor), MainMenu_S12_None (the LED screen and its
layers: dot panel, star lights, title logo, fog, scaffolds) and CharacterSelection_Lighting (the lights).

    1. D:/FinalsProjects/Tools/map_export/export_map.bat Frontend --skip Event Sponsors Reforge Collection
       (writes <Maps>/Frontend_work/placements.json: every mesh and light of the main menu's sublevels, with transforms)
    2. python -I dev_tools/build_lobby.py <placements.json> [<out file>]

Output: {"version", "spot": [x, y, z] (game cm: where the home screen puts the character, facing -X),
"camera": {loc, target, lens, sensor} (the Play camera: it looks at the character), "placements": [{actor, mesh,
materials, chain}], "lights": [...as map_extract wrote them], "files": [game paths to export]}.
"""
import json
import os
import sys

LEVELS = {"CharacterSelection_Environment", "MainMenu_S12_None"}
LIGHT_LEVELS = {"CharacterSelection_Environment", "CharacterSelection_Lighting"}
GAME = "Discovery/Content/"
# the layers are built by the add-on (the game draws them with shaders Cycles can't run); these are what they need
EXTRA_FILES = [
    "Discovery/Content/Discovery/Textures/Sponsors/THEFINALS/Misc/T_THEFINALS_01_IconStroke_A.uasset",
    "Discovery/Content/Discovery/Effects/Textures/Noises/T_FX_Noise_07.uasset",
]
KEEP_MATERIALS = ("MI_MainStageBack",)       # the stage's back floor keeps the game's own material


def game_path(object_path):
    p = object_path.split(".")[0]
    return GAME + p[len("/Game/"):] if p.startswith("/Game/") else p.lstrip("/")


def main(src, out):
    d = json.load(open(src, encoding="utf-8"))
    placements = []
    for p in d["placements"]:
        if p["level"] not in LEVELS:
            continue
        placements.append({"actor": p["actor"], "mesh": p["mesh"], "materials": p["materials"], "chain": p["chain"]})
    lights = [l for l in d.get("lights", []) if l["level"] in LIGHT_LEVELS]
    files = []
    for p in placements:
        if p["mesh"].startswith("/Engine/"):
            continue
        files.append(game_path(p["mesh"]) + ".uasset")
        for m in p["materials"]:
            if m and any(k in m for k in KEEP_MATERIALS):
                files.append(game_path(m) + ".uasset")
    files = list(dict.fromkeys(files + EXTRA_FILES))
    cat = {"version": 1, "spot": [420.0, 0.0, 0.0],
           "camera": {"loc": [40.07273, 0.0, 79.33126], "target": [420.0, 0.0, 140.0], "lens": 38.0, "sensor": 23.76},
           "placements": placements, "lights": lights, "files": files}
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(cat, fh, separators=(",", ":"))
    print(f"{len(placements)} placements, {len(lights)} lights, {len(files)} files -> {out}")
    for f in files:
        print("  ", f)


if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else os.path.join(here, "..", "finals_texturer", "data", "lobby.json"))
