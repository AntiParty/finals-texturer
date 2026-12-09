"""Emotes tab: play one of the game's emotes on a character, with its props.

The catalog (data/emotes.json, built by dev_tools/build_emotes.py from the game files) lists every emote by its in-game
name with its description, icon, animation clips and props. A clip is one .psa under Animation/AnimationDatabase; the
Export Now button fetches it (and the emote's icon). Play bakes the clip onto the selected character as keyframes (the
same retargeting the Posing tab uses, so it works on the raw game rig, the simplified one and an Auto-Rig Pro rig);
the timeline is set to the clip. The game's data doesn't say which emote uses which prop, so props have their own list
(every mesh in Items/Emotes: a trophy, a flag, a guitar) and are imported at the origin; the few that match their
emote by name are also offered under the emote. Props that animate on their own skeleton (a teddy bear, a notepad,
wings) are not animated.
"""

import json
import os
import zlib

import bpy
from bpy.props import EnumProperty, IntProperty

from . import importer, posing, search, ui
from .ue_assets import Log

_FILE = os.path.join(os.path.dirname(__file__), "data", "emotes.json")
_ctx = {"root": lambda context: "", "report": None}
_data = {"emotes": None, "by_id": {}, "props": None, "prop_by_id": {}}
_items_cache = {}
_items_keep = []
GROUPS = (("ALL", "All emotes", "Every emote"),
          ("Emote", "Emote items", "The emotes you collect and equip"),
          ("In-game", "In-game gestures", "The quick gestures in the emote wheel (clap, high five, salute...)"))
EMOTE_PROP = "ft_emote"          # id of the emote last played, on the body armature


def _root(context):
    return _ctx["root"](context)


def clear_cache():
    _items_cache.clear()


def _num(key):
    return zlib.crc32(key.encode()) & 0xFFFFF


def _load():
    if _data["emotes"] is None:
        try:
            with open(_FILE, encoding="utf-8") as fh:
                raw = json.load(fh)
        except (OSError, ValueError):
            raw = {}
        _data["emotes"] = raw.get("emotes", [])
        _data["props"] = raw.get("props", [])
        _data["by_id"] = {e["id"]: e for e in _data["emotes"]}
        _data["prop_by_id"] = {p["id"]: p for p in _data["props"]}


def emotes():
    _load()
    return _data["emotes"]


def props():
    _load()
    return _data["props"]


def prop_by_id(pid):
    _load()
    return _data["prop_by_id"].get(pid)


def mesh_file(root, mesh):
    base = _game_file(root, mesh["path"], "")
    for ext in (".pskx", ".psk"):
        if os.path.isfile(base + ext):
            return base + ext
    return ""


def prop_exported(root, prop):
    return bool(root and prop and all(mesh_file(root, m) for m in prop["meshes"]))


def emote_by_id(eid):
    emotes()
    return _data["by_id"].get(eid)


def display_name(e):
    return e["name"]


def clip_by_id(e, cid):
    return next((c for c in e["clips"] if c["path"] == cid), None) if e else None


def _game_file(root, path, ext):
    return os.path.join(root, *path.split("/")) + ext if root else ""


def clip_file(root, clip):
    """The clip's .psa in the Exports folder: its own game path, else a same-named file in Animations/Emotes
    (where finals_anim_export puts them)."""
    if not root or not clip:
        return ""
    f = _game_file(root, clip["path"], ".psa")
    if os.path.isfile(f):
        return f
    folder = os.path.join(root, "Animations", "Emotes")
    want = os.path.basename(clip["path"]).lower() + ".psa"
    try:
        for name in os.listdir(folder):
            if name.lower() == want:
                return os.path.join(folder, name)
    except OSError:
        pass
    return ""


def icon_file(root, e):
    f = _game_file(root, e["icon"], ".png") if e and e.get("icon") else ""
    return f if f and os.path.isfile(f) else ""


def export_paths(e, clip):
    paths = []
    if clip:
        paths.append(clip["path"] + ".uasset")
    if e and e.get("icon"):
        paths.append(e["icon"] + ".uasset")
    return paths


def _in_group(e, group):
    return group == "ALL" or e.get("group") == group


# ─────────────────────────────────────────────────────────────────────────────
# UI lists
# ─────────────────────────────────────────────────────────────────────────────

def _emote_items(self, context):
    context = context or bpy.context
    sc = getattr(context, "scene", None)
    group = getattr(sc, "ft_emote_group", "ALL") if sc else "ALL"
    items = _items_cache.get(("emotes", group))
    if items is None:
        items = []
        names = {}
        for e in emotes():
            names[e["name"]] = names.get(e["name"], 0) + 1
        for e in emotes():
            if not _in_group(e, group):
                continue
            label = e["name"] if names[e["name"]] == 1 else f"{e['name']} ({e['id']})"
            tip = e["desc"] or e["id"]
            items.append((e["id"], label, tip, "ANIM" if e["clips"] else "ERROR", _num(e["id"])))
        if not items:
            items.append(("NONE", "No emotes", "", "ERROR", 0))
        _items_cache[("emotes", group)] = items
        _items_keep.append(items)
    return items


def _clip_items(self, context):
    context = context or bpy.context
    sc = getattr(context, "scene", None)
    e = emote_by_id(getattr(sc, "ft_emote", "")) if sc else None
    root = _root(context)
    key = ("clips", root, e["id"] if e else "")
    hit = _items_cache.get(key)
    if hit is not None:
        return hit
    items = []
    for c in (e["clips"] if e else []):
        ok = bool(clip_file(root, c))
        items.append((c["path"], c["name"], "Exported" if ok else "Not exported (Export Now)",
                      "CHECKMARK" if ok else "ERROR", _num(c["path"])))
    if not items:
        items.append(("NONE", "No animation", "The game files don't name an animation for this emote", "ERROR", 0))
    _items_cache[key] = items
    _items_keep.append(items)
    return items


def _prop_items(self, context):
    items = _items_cache.get("props")
    if items is None:
        items = [(p["id"], p["name"], f"{len(p['meshes'])} mesh(es)", "PACKAGE", _num("prop:" + p["id"]))
                 for p in props()]
        if not items:
            items.append(("NONE", "No props", "", "ERROR", 0))
        _items_cache["props"] = items
        _items_keep.append(items)
    return items


def _on_emote(self, context):
    items = _clip_items(self, context)
    try:
        context.scene.ft_emote_clip = items[0][0]
    except (TypeError, IndexError):
        pass


def _on_group(self, context):
    items = _emote_items(self, context)
    try:
        context.scene.ft_emote = items[0][0]
    except (TypeError, IndexError):
        pass


def _selected(context):
    e = emote_by_id(context.scene.ft_emote)
    return e, clip_by_id(e, context.scene.ft_emote_clip)


# ─────────────────────────────────────────────────────────────────────────────
# Operators
# ─────────────────────────────────────────────────────────────────────────────

class FT_OT_emote_play(bpy.types.Operator):
    """Play the chosen emote on the selected character: the clip is keyed onto it from the start frame and the
    timeline is set to it (works on the game rig, the simplified rig and an Auto-Rig Pro rig)"""
    bl_idname = "finals_texturer.emote_play"
    bl_label = "Play Emote"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        e, clip = _selected(context)
        if e is None or clip is None:
            self.report({"ERROR"}, "Pick an emote with an animation first")
            return {"CANCELLED"}
        body, rig = posing.find_target(context)
        if body is None:
            self.report({"ERROR"}, "Select a character first: its body, head, clothing or its Auto-Rig Pro rig")
            return {"CANCELLED"}
        f = clip_file(_root(context), clip)
        if not f:
            self.report({"ERROR"}, "This emote isn't exported yet: use Export Now")
            return {"CANCELLED"}
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        try:
            frames = posing.bake(body, f, start=context.scene.ft_emote_start, step=1, rig=rig)
        except (RuntimeError, ValueError, OSError) as err:
            self.report({"ERROR"}, f"Couldn't play it: {err}")
            return {"CANCELLED"}
        body[EMOTE_PROP] = e["id"]
        sc = context.scene
        self.report({"INFO"}, f"'{e['name']}' on '{body.name}': {frames} frames "
                              f"({frames / max(sc.render.fps, 1):.1f} s), frames {sc.frame_start}-{sc.frame_end}")
        return {"FINISHED"}


class FT_OT_emote_rest(bpy.types.Operator):
    """Take the emote off the selected character: remove its keys and put it back in its rest pose"""
    bl_idname = "finals_texturer.emote_rest"
    bl_label = "Rest Pose"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        body, rig = posing.find_target(context)
        if body is None:
            self.report({"ERROR"}, "Select a character first")
            return {"CANCELLED"}
        target = rig if rig is not None else body
        if target.animation_data is not None:
            target.animation_data.action = None
        posing.reset(body, rig)
        if EMOTE_PROP in body:
            del body[EMOTE_PROP]
        self.report({"INFO"}, f"'{body.name}' is in its rest pose")
        return {"FINISHED"}


def import_meshes(context, meshes):
    """Import prop meshes (dicts: name, path) at the origin with their materials. Returns (done, missing names)."""
    from . import objects_tab
    log = Log()
    done, missing = 0, []
    for m in meshes:
        obj = {"id": m["path"], "name": m["name"], "category": "Emote props", "path": m["path"], "kind": ""}
        try:
            objs = objects_tab.import_object(context, obj, log)
        except (RuntimeError, ValueError, OSError) as err:
            log.warn(f"{m['name']}: {err}")
            objs = []
        if objs:
            done += 1
        else:
            missing.append(m["name"])
    if log.lines:
        importer.write_log(log)
    return done, missing


class FT_OT_emote_props(bpy.types.Operator):
    """Import the prop meshes that go with this emote (matched by name) at the origin, with their materials"""
    bl_idname = "finals_texturer.emote_props"
    bl_label = "Import Props"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        e, _clip = _selected(context)
        if e is None or not e["props"]:
            self.report({"ERROR"}, "This emote has no prop meshes")
            return {"CANCELLED"}
        done, missing = import_meshes(context, e["props"])
        if not done:
            self.report({"ERROR"}, "Props not exported: export them in the Props box below first (see Show Log)")
            return {"CANCELLED"}
        msg = f"Imported {done} prop(s) of '{e['name']}'"
        if missing:
            msg += f"; not exported: {', '.join(missing[:3])}"
        self.report({"INFO"}, msg)
        return {"FINISHED"}


class FT_OT_emote_prop_import(bpy.types.Operator):
    """Import the chosen prop (every mesh in its folder) at the origin, with its materials"""
    bl_idname = "finals_texturer.emote_prop_import"
    bl_label = "Import Prop"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        prop = prop_by_id(context.scene.ft_emote_prop)
        if prop is None:
            self.report({"ERROR"}, "Pick a prop first")
            return {"CANCELLED"}
        done, missing = import_meshes(context, prop["meshes"])
        if not done:
            self.report({"ERROR"}, "Prop not exported: use Export Now first (see Show Log)")
            return {"CANCELLED"}
        msg = f"Imported '{prop['name']}'"
        if missing:
            msg += f"; not exported: {', '.join(missing[:3])}"
        self.report({"INFO"}, msg)
        return {"FINISHED"}


# ─────────────────────────────────────────────────────────────────────────────
# Panel
# ─────────────────────────────────────────────────────────────────────────────

def _find(context, query):
    q = query.lower().split()
    out = []
    for e in emotes():
        text = f"{e['name']} {e['id']} {e['desc']}".lower()
        if all(t in text for t in q):
            out.append((e["id"], e["name"], e["rarity"] or e.get("group", ""), -1, "ANIM"))
    for p in props():
        if all(t in p["name"].lower() for t in q):
            out.append(("prop:" + p["id"], f"Prop: {p['name']}", "Props", -1, "PACKAGE"))
    return out


def _pick(context, ident):
    if ident.startswith("prop:"):
        try:
            context.scene.ft_emote_prop = ident[5:]
        except TypeError:
            pass
        return
    e = emote_by_id(ident)
    if e is None:
        return
    try:
        context.scene.ft_emote_group = "ALL"
        context.scene.ft_emote = e["id"]
    except TypeError:
        pass


def _wrapped(layout, text, width=46, lines=3):
    words, row, rows = text.split(), "", []
    for w in words:
        if len(row) + len(w) + 1 > width:
            rows.append(row)
            row = w
        else:
            row = f"{row} {w}".strip()
    rows.append(row)
    for r in rows[:lines]:
        layout.label(text=r)
    if len(rows) > lines:
        layout.label(text="…")


def _draw_options(col, context):
    col.prop(context.scene, "ft_emote_start")


def draw(layout, context):
    sc = context.scene
    root = _root(context)
    search.draw(layout, context, "emote", "Emote name or words from its description")
    col = layout.column(align=True)
    col.prop(sc, "ft_emote_group", text="Show")
    col.prop(sc, "ft_emote", text="Emote")
    e, clip = _selected(context)
    if e is None:
        layout.label(text="No emote data found", icon="ERROR")
        return
    if len(e["clips"]) > 1:
        col.prop(sc, "ft_emote_clip", text="Clip")
    shown = icon_file(root, e)
    if shown:
        ui.draw_preview(layout, shown)
    if e["desc"]:
        _wrapped(layout.column(align=True), e["desc"])
    if e["rarity"] and e["rarity"] != "Common":
        layout.label(text=e["rarity"], icon="SOLO_ON")
    if not e["clips"]:
        layout.label(text="The game files don't name an animation for this emote", icon="INFO")
    elif root:
        ok = bool(clip_file(root, clip))
        ui.draw_status(layout, 2 if ok else 0, "Animation exported" if ok else "Animation not exported",
                       export=export_paths(e, clip), what=e["name"])
        if e["prop_clips"]:
            layout.label(text="Also animates: " + ", ".join(p["name"] for p in e["prop_clips"][:3]) + " (not applied)",
                         icon="INFO")
    box = layout.box()
    body, rig = posing.find_target(context)
    if body is None:
        box.label(text="Select a character (body, head, clothing or ARP rig)", icon="INFO")
    else:
        box.label(text=f"Character: {body.name}", icon="ARMATURE_DATA")
        if rig is not None:
            box.label(text=f"Played through Auto-Rig Pro: {rig.name}", icon="POSE_HLT")
        cur = emote_by_id(body.get(EMOTE_PROP, ""))
        if cur is not None:
            box.label(text=f"Emote: {cur['name']}", icon="CHECKMARK")
    row = layout.row(align=True)
    row.scale_y = 1.3
    row.operator(FT_OT_emote_play.bl_idname, icon="PLAY")
    row.operator(FT_OT_emote_rest.bl_idname, icon="LOOP_BACK")
    if e["props"]:
        layout.operator(FT_OT_emote_props.bl_idname, text=f"Import Props of This Emote ({len(e['props'])})",
                        icon="PACKAGE")
    box = layout.box()
    box.label(text="Props", icon="PACKAGE")
    box.prop(sc, "ft_emote_prop", text="")
    prop = prop_by_id(sc.ft_emote_prop)
    if prop is not None and root:
        ok = prop_exported(root, prop)
        ui.draw_status(box, 2 if ok else 0, "Prop exported" if ok else "Prop not exported",
                       export=[m["path"] + ".uasset" for m in prop["meshes"]], what=prop["name"])
    box.operator(FT_OT_emote_prop_import.bl_idname, icon="IMPORT")
    ui.draw_options(layout, context, "EMOTES", lambda c: _draw_options(c, context))


CLASSES = (FT_OT_emote_play, FT_OT_emote_rest, FT_OT_emote_props, FT_OT_emote_prop_import)


def register(root_getter, report):
    _ctx.update(root=root_getter, report=report)
    for c in CLASSES:
        bpy.utils.register_class(c)
    bpy.types.Scene.ft_emote_group = EnumProperty(name="Show", items=GROUPS, default="ALL", update=_on_group,
                                                  description="Which emotes to list")
    bpy.types.Scene.ft_emote = EnumProperty(
        name="Emote", items=_emote_items, update=_on_emote,
        description="The game's emotes by their in-game name (a tick on the icon = it has an animation)")
    bpy.types.Scene.ft_emote_clip = EnumProperty(
        name="Clip", items=_clip_items,
        description="An emote can have several clips (variants, or one per character). Check = exported")
    bpy.types.Scene.ft_emote_prop = EnumProperty(
        name="Prop", items=_prop_items,
        description="Props of the emotes (a trophy, a flag, a guitar...). The game's data doesn't say which emote "
                    "uses which, so they are listed by themselves")
    bpy.types.Scene.ft_emote_start = IntProperty(
        name="Start Frame", default=1, min=0,
        description="The scene frame the emote's first frame lands on")
    search.add_tab("emote", _find, _pick, "Emote name or words from its description")


def unregister():
    search.remove_tab("emote")
    del bpy.types.Scene.ft_emote_start
    del bpy.types.Scene.ft_emote_prop
    del bpy.types.Scene.ft_emote_clip
    del bpy.types.Scene.ft_emote
    del bpy.types.Scene.ft_emote_group
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
