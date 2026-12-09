"""Outfit files: save what a character wears to a small .ftoutfit file, and load it into any Blender file.

A saved outfit is the character (face, body class and type, body paint / makeup) and the skin of every clothing
piece, all as paths relative to the Exports folder, so the file doesn't depend on where your Exports folder is or
on the .blend it came from. Loading imports the character, imports each piece with its skin and attaches it, the
same way the Character and Clothing tabs do, so the result is a normal Finals Texturer character.

File format (JSON, version 1):
  {"format": "finals_texturer.outfit", "version": 1, "name": "…",
   "character": {"face": "<DA_Head path>", "class": "L|M|H", "gender": "male|female", "muscular": false,
                 "cosmetics": {"<DA path>": ["slot", …]}},
   "items": [{"skin": "<DA path>", "name": "…"}], "number": 8}
Only Exports-relative game paths are stored: no personal folders, no game files.

What is not saved: weapons, material tweaks made by hand, poses and the rig (a loaded outfit is the plain character
and clothing; rig and pose it again).
"""

import json
import os

import bpy
from bpy.props import BoolProperty, StringProperty
from bpy_extras.io_utils import ExportHelper, ImportHelper

from . import character, clothing_tab, cosmetics, importer, posing, rigging
from .ue_assets import Log

FORMAT = "finals_texturer.outfit"
VERSION = 1
EXT = ".ftoutfit"
_ctx = {"root": lambda context: "", "report": None}


def _root(context):
    return _ctx["root"](context)


def game_path(path):
    """Exports-relative game path ('Discovery/Content/…') of a stored file path, or ''."""
    p = (path or "").replace("\\", "/")
    i = p.find("Discovery/Content/")
    return p[i:] if i >= 0 else ""


def _display(path):
    return os.path.splitext(os.path.basename(path))[0].replace("DA_", "", 1)


def find_character(context):
    """The body armature of the selected character, else the only character in the file, else None."""
    body, _rig = posing.find_target(context)
    if body is not None:
        return body
    bodies = [o for o in bpy.data.objects if o.type == "ARMATURE" and o.get("ft_char_role") == "body"]
    return bodies[0] if len(bodies) == 1 else None


def collect(context):
    """The outfit as a dict, plus notes about what was left out. Raises ValueError when there's nothing to save."""
    body = find_character(context)
    meshes = list(rigging.meshes_using_armature(body)) if body is not None else []
    if body is not None:                                            # hats, hair, wings: parented to a bone, not skinned
        meshes += [o for o in body.children if o.type == "MESH" and o.parent_type == "BONE" and o not in meshes]
    meshes += [o for o in context.selected_objects if o.type == "MESH" and o not in meshes]
    skins, skipped = [], 0
    for o in meshes:
        if o.get("ft_char_role"):                                   # body, head and the like: the character itself
            continue
        skin = game_path(o.get("ft_outfit_skin", ""))
        if not skin:
            skipped += 1
            continue
        if "/Characters/" not in skin or not os.path.basename(skin).startswith("DA_"):
            skipped += 1                                            # weapons, lone material skins
            continue
        if skin not in skins:
            skins.append(skin)
    data = {"format": FORMAT, "version": VERSION, "name": "", "items": [
        {"skin": s, "name": _display(s)} for s in skins], "number": int(getattr(context.scene, "ft_number", 8))}
    if body is not None:
        cls, gender, muscular = rigging.character_settings(body, context.scene)
        src = next((o for o in [body] + meshes if o.get("ft_char_face")), None)
        face = (src or body).get("ft_char_face", "") if src else ""
        data["character"] = {"face": face, "class": cls, "gender": gender, "muscular": bool(muscular),
                             "cosmetics": cosmetics.worn(body)}
    if not data["items"] and "character" not in data:
        raise ValueError("Nothing to save: select a character (or the clothing pieces) first")
    return data, skipped


def validate(data):
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise ValueError("This isn't a Finals Texturer outfit file")
    if int(data.get("version", 0)) > VERSION:
        raise ValueError("This outfit was saved by a newer Finals Texturer: update the add-on to load it")
    for it in data.get("items", []):
        if not isinstance(it, dict) or not isinstance(it.get("skin"), str):
            raise ValueError("The outfit file is damaged (an item has no skin)")
    return data


class FT_OT_outfit_save(bpy.types.Operator, ExportHelper):
    """Save the selected character's outfit (face, body class and every clothing piece's skin) to a file you can load into any Blender file"""
    bl_idname = "finals_texturer.outfit_save"
    bl_label = "Save Outfit"

    filename_ext = EXT
    filter_glob: StringProperty(default="*" + EXT, options={"HIDDEN"})

    def execute(self, context):
        try:
            data, skipped = collect(context)
        except ValueError as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        data["name"] = os.path.splitext(os.path.basename(self.filepath))[0]
        try:
            with open(self.filepath, "w", encoding="utf-8") as fh:
                json.dump(data, fh, indent=1)
        except OSError as e:
            self.report({"ERROR"}, f"Couldn't write the file: {e}")
            return {"CANCELLED"}
        msg = f"Saved {len(data['items'])} piece(s)" + (" and the character" if "character" in data else "")
        if skipped:
            msg += f" ({skipped} part(s) left out: weapons or items without a skin file)"
        self.report({"INFO"}, f"{msg} to {os.path.basename(self.filepath)}")
        return {"FINISHED"}


class FT_OT_outfit_load(bpy.types.Operator, ImportHelper):
    """Load an outfit file: imports the character and every piece with its skin and attaches them"""
    bl_idname = "finals_texturer.outfit_load"
    bl_label = "Load Outfit"
    bl_options = {"REGISTER", "UNDO"}

    filename_ext = EXT
    filter_glob: StringProperty(default="*" + EXT, options={"HIDDEN"})
    with_character: BoolProperty(
        name="Import the character", default=True,
        description="Import the saved character (face and body). Off: put the clothing on the character you "
                    "selected (or import it loose)")

    def execute(self, context):
        sc = context.scene
        root = _root(context)
        try:
            with open(self.filepath, encoding="utf-8") as fh:
                data = validate(json.load(fh))
        except json.JSONDecodeError:
            self.report({"ERROR"}, "Couldn't read the outfit: the file is damaged or isn't an outfit file")
            return {"CANCELLED"}
        except (OSError, ValueError) as e:
            self.report({"ERROR"}, f"Couldn't read the outfit: {e}")
            return {"CANCELLED"}
        log = Log()
        char = data.get("character") or {}
        cls = char.get("class") or sc.ft_char_class
        gender = char.get("gender", "male")
        body = None
        made = []
        if self.with_character and char.get("face"):
            face = character.face_by_id(root, char["face"])
            if face is None or not os.path.isfile(face["path"]):
                log.warn(f"The saved face ({char['face'].rsplit('/', 1)[-1]}) isn't exported here: "
                         "export it with Export Now in the Character tab, then load again for the character.")
            else:
                try:
                    made = character.import_character(context, face, cls, gender, bool(char.get("muscular")), log)
                except RuntimeError as e:
                    self.report({"ERROR"}, str(e))
                    return {"CANCELLED"}
                body = next((o for o in made if o.type == "ARMATURE" and o.get("ft_char_role") == "body"), None)
        elif not self.with_character:
            body = posing.find_target(context)[0]
            if body is not None:
                cls, gender, _m = rigging.character_settings(body, sc)
        pieces, missing = [], []
        with clothing_tab._Gender(gender):
            for it in data.get("items", []):
                path = os.path.join(root, *it["skin"].split("/"))
                if not os.path.isfile(path):
                    missing.append(it)
                    continue
                try:
                    pieces += importer.import_item(path, root, log, whole_skin=True, lod_hint=cls)
                except RuntimeError as e:
                    log.warn(f"{it.get('name', it['skin'])}: {e}")
        if body is not None and pieces:
            clothing_tab._attach(context, body, pieces, log)
        pieces = clothing_tab._alive(pieces)
        if body is not None:
            worn = char.get("cosmetics") or {}
            ok = []
            for rel in worn:
                if os.path.isfile(os.path.join(root, *rel.split("/"))):
                    cosmetics.equip(body, root, rel)
                    ok.append(rel)
                else:
                    missing.append({"skin": rel, "name": _display(rel)})
            if ok:
                cosmetics.apply(body, root, log)
        if data.get("number") is not None:
            sc.ft_number = int(data["number"])
        if missing:
            folders = sorted({m["skin"].rsplit("/Skins/", 1)[0].rsplit("/", 1)[-1] for m in missing})
            log.warn(f"{len(missing)} piece(s) aren't exported here and were skipped: "
                     + ", ".join(m.get("name", m["skin"]) for m in missing)
                     + ". Find them in the Clothing tab and press Export Now (folders: " + ", ".join(folders) + "), "
                     "then load the outfit again.")
        _ctx["report"](self, log, sum(1 for o in made + pieces if o.type == "MESH"))
        return {"FINISHED"} if (made or pieces) else {"CANCELLED"}

    def draw(self, context):
        self.layout.prop(self, "with_character")


CLASSES = (FT_OT_outfit_save, FT_OT_outfit_load)


def draw(layout, context):
    """Two buttons for the Clothing tab."""
    box = layout.box()
    box.label(text="Outfit file", icon="FILE")
    row = box.row(align=True)
    row.operator(FT_OT_outfit_save.bl_idname, text="Save Outfit…", icon="EXPORT")
    row.operator(FT_OT_outfit_load.bl_idname, text="Load Outfit…", icon="IMPORT")


def register(root_getter, report):
    _ctx["root"], _ctx["report"] = root_getter, report
    for c in CLASSES:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
