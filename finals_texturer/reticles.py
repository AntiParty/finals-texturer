"""Reticles for sights: a small glowing shape at an optic's reticle point, in your own style.

The game draws a sight's reticle on screen while you aim (a post-process material, M_PP_Scope, with a reticle
texture, a colour, a scale and an opacity), so the sight meshes themselves only have an empty window. Here the
reticle is a real object: a small plane in the sight's own space at the mesh's "Sight_Reticle" socket (the point the
game lines up with the centre of the view), facing the shooter, with an emission material, so it shows through the
sight's window from the shooter's side and moves with the weapon. Pick a shape (dot, plus, ring and dot, the game's own
reticle textures, or any image: white on black, or with transparency), a colour, a size and a glow. "Game default"
uses the shape and colour the game gives that sight (data/sights.json "reticle").

Sights without a reticle socket (iron sights, battlesights, scopes) get none.
"""

import os

import bpy
import numpy as np
from bpy.props import EnumProperty, FloatProperty, FloatVectorProperty, StringProperty

from . import importer

OBJ_PROP = "ft_reticle"
SHAPES = ("DOT", "PLUS", "PLUS_GAP", "CIRCLE_DOT", "CROSSHAIR")
GAME_TEXTURES = {"HOLO_04": "T_Reticle_Holo_04", "HOLO_07": "T_Reticle_Holo_07", "HOLO_08": "T_Reticle_Holo_08",
                 "REFLEX_01": "T_Reticle_Reflex_01", "T_02": "T_Reticle_T_02", "SCOPE_01": "T_Scope_Reticle_01"}
STYLES = (
    ("NONE", "None", "No reticle"),
    ("GAME", "Game default", "The shape and colour the game gives this sight"),
    ("DOT", "Dot", "A small round dot"),
    ("PLUS", "Plus", "Thin crossed lines"),
    ("PLUS_GAP", "Plus with gap", "Crossed lines with a gap in the middle"),
    ("CIRCLE_DOT", "Ring and dot", "A ring with a dot in the middle"),
    ("CROSSHAIR", "Crosshair", "Crossed lines inside a thin ring"),
    ("HOLO_04", "Game: ring and dot", "The game's T_Reticle_Holo_04"),
    ("HOLO_07", "Game: brackets", "The game's T_Reticle_Holo_07"),
    ("HOLO_08", "Game: ticked ring", "The game's T_Reticle_Holo_08"),
    ("REFLEX_01", "Game: chevron bar", "The game's T_Reticle_Reflex_01"),
    ("T_02", "Game: bar and ladder", "The game's T_Reticle_T_02"),
    ("SCOPE_01", "Game: scope", "The game's T_Scope_Reticle_01"),
    ("CUSTOM", "Custom image", "Your own image: white on black, or with transparency. It is tinted with the colour"),
)


# ── shapes ──

def _grid(n):
    ax = (np.arange(n) + 0.5) / n * 2.0 - 1.0
    x, y = np.meshgrid(ax, -ax)
    return x, y, 2.0 / n


def shape_mask(kind, n=256):
    """A reticle shape as an n×n float mask (1 = shape) in a square whose edge is the reticle's size."""
    x, y, px = _grid(n)
    r = np.hypot(x, y)
    soft = lambda d, w: np.clip(0.5 - d / max(w, px), 0.0, 1.0)         # an anti-aliased edge: d = distance outside
    line = 0.025
    cross = np.maximum(soft(np.abs(y) - line, px) * (np.abs(x) <= 0.85), soft(np.abs(x) - line, px) * (np.abs(y) <= 0.85))
    if kind == "DOT":
        return soft(r - 0.09, px * 1.5)
    if kind == "PLUS":
        return np.clip(cross, 0, 1)
    if kind == "PLUS_GAP":
        return np.clip(cross * (r >= 0.16), 0, 1)
    if kind == "CIRCLE_DOT":
        return np.clip(np.maximum(soft(np.abs(r - 0.82) - 0.035, px * 1.5), soft(r - 0.07, px * 1.5)), 0, 1)
    if kind == "CROSSHAIR":
        ring = soft(np.abs(r - 0.9) - 0.012, px)
        return np.clip(np.maximum(cross * (r >= 0.14) * (r <= 0.9), ring), 0, 1)
    return np.zeros((n, n))


def _shape_image(kind):
    name = f"FT_Reticle_{kind}"
    img = bpy.data.images.get(name)
    if img is not None:
        return img
    m = shape_mask(kind)
    n = m.shape[0]
    img = bpy.data.images.new(name, n, n, alpha=True)
    img.colorspace_settings.name = "Non-Color"          # before the pixels: changing it later regenerates (blanks) them
    px = np.empty((n, n, 4), dtype=np.float32)
    px[..., 0] = px[..., 1] = px[..., 2] = m
    px[..., 3] = 1.0
    img.pixels.foreach_set(px.ravel())
    img.update()
    img.pack()
    return img


def _file_image(path):
    img = bpy.data.images.load(path, check_existing=True)
    img.colorspace_settings.name = "Non-Color"
    return img


def game_texture_file(root, name):
    return os.path.join(root, "Discovery", "Content", "Discovery", "Items", "Firearms", "Shared", "Sights",
                        "Reticles", name + ".png")


# ── object ──

def _material(name, image, color, glow, opacity):
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = image
    tex.interpolation = "Linear"
    tex.extension = "CLIP"
    bw = nt.nodes.new("ShaderNodeRGBToBW")
    mul = nt.nodes.new("ShaderNodeMath")
    mul.operation = "MULTIPLY"
    mul.inputs[1].default_value = opacity
    mul.use_clamp = True
    # transparent images use their alpha as well, so a cut-out PNG works as it is
    amul = nt.nodes.new("ShaderNodeMath")
    amul.operation = "MULTIPLY"
    emi = nt.nodes.new("ShaderNodeEmission")
    emi.inputs["Color"].default_value = (*color, 1.0)
    emi.inputs["Strength"].default_value = glow
    clear = nt.nodes.new("ShaderNodeBsdfTransparent")
    mix = nt.nodes.new("ShaderNodeMixShader")
    nt.links.new(tex.outputs["Color"], bw.inputs["Color"])
    nt.links.new(bw.outputs["Val"], amul.inputs[0])
    nt.links.new(tex.outputs["Alpha"], amul.inputs[1])
    nt.links.new(amul.outputs[0], mul.inputs[0])
    nt.links.new(mul.outputs[0], mix.inputs[0])
    nt.links.new(clear.outputs[0], mix.inputs[1])
    nt.links.new(emi.outputs[0], mix.inputs[2])
    nt.links.new(mix.outputs[0], out.inputs["Surface"])
    for i, n in enumerate((tex, bw, amul, mul, emi, clear, mix, out)):
        n.location = (-700 + i * 200, 0)
    try:
        mat.surface_render_method = "BLENDED"                 # Blender 4.2+: sorted transparency for the glow
    except (AttributeError, TypeError):
        mat.blend_method = "BLEND"
    return mat


def _plane(name, centre, half, collection):
    """A plane in the sight's own space at `centre`, facing the shooter: the sight's X axis is forward, so the
    plane lies in Y/Z; Y is mirrored by the importer, so the shooter's right is -Y."""
    cx, cy, cz = centre
    verts = [(cx, cy + half, cz - half), (cx, cy - half, cz - half), (cx, cy - half, cz + half), (cx, cy + half, cz + half)]
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], [(0, 1, 2, 3)])
    uv = me.uv_layers.new(name="UVMap")
    for loop, p in zip(me.loops, ((0, 0), (1, 0), (1, 1), (0, 1))):
        uv.data[loop.index].uv = p
    ob = bpy.data.objects.new(name, me)
    collection.objects.link(ob)
    ob[OBJ_PROP] = True
    for attr in ("visible_shadow", "visible_glossy", "visible_transmission", "visible_volume_scatter"):
        if hasattr(ob, attr):
            setattr(ob, attr, False)                           # a light overlay: no shadow, no reflection
    return ob


def remove(objs):
    """Take the reticle off a weapon (its objects among, or parented below, `objs`)."""
    gone = 0
    pool = {o for o in objs if o is not None}
    for o in list(pool):
        pool.update(o.children_recursive)
    for o in [o for o in pool if o.get(OBJ_PROP)]:
        me = o.data
        bpy.data.objects.remove(o, do_unlink=True)
        if me is not None and me.users == 0:
            bpy.data.meshes.remove(me)
        gone += 1
    return gone


def sight_mesh(objs, sight):
    """(mesh object, reticle point [x, y, z] cm in the mesh's space) of the sight part that has a reticle socket."""
    from . import weapons
    from .ue_assets import asset_name
    for part in (sight or {}).get("parts", []):
        loc = weapons.reticle_of(part.get("mesh", ""))
        if not loc:
            continue
        name = asset_name(part["mesh"]).split(".")[0]
        for o in objs:
            pool = [o] + list(o.children_recursive)
            for c in pool:
                if c.type == "MESH" and c.name.split(".")[0] == name:
                    return c, loc
    return None, None


def resolve(root, sight, style, color, image_path):
    """(image, colour, opacity, text) for a style; image is None when it can't be made."""
    game = (sight or {}).get("reticle") or {}
    if style == "GAME":
        tex = game.get("texture", "")
        f = game_texture_file(root, tex) if tex else ""
        if tex and os.path.isfile(f):
            img = _file_image(f)
        else:                                                  # T_Default_01_A: the game's plain ring or dot
            img = _shape_image("CIRCLE_DOT" if game.get("circle") else "DOT")
        c = tuple(game.get("color") or (1.0, 0.0, 0.0))
        return img, (c if any(c) else tuple(color)), float(game.get("opacity") or 0.9), "game reticle"
    if style in GAME_TEXTURES:
        f = game_texture_file(root, GAME_TEXTURES[style])
        if not os.path.isfile(f):
            return None, tuple(color), 1.0, f"{GAME_TEXTURES[style]} isn't exported (Shared/Sights/Reticles)"
        return _file_image(f), tuple(color), 1.0, GAME_TEXTURES[style]
    if style == "CUSTOM":
        p = bpy.path.abspath(image_path or "")
        if not p or not os.path.isfile(p):
            return None, tuple(color), 1.0, "pick an image file for the custom reticle"
        return _file_image(p), tuple(color), 1.0, os.path.basename(p)
    return _shape_image(style), tuple(color), 1.0, style.lower()


def apply(context, objs, sight, log=None):
    """(Re)make the reticle of the scene's current style on a weapon. Returns the new object or None."""
    from . import weapons
    sc = context.scene
    style = sc.ft_reticle_style
    remove(objs)
    if style == "NONE":
        return None
    root = weapons._root(context)
    mesh, loc = sight_mesh(objs, sight)
    if mesh is None:
        if log:
            log.info("This sight has no reticle point (iron sights, battlesights and scopes don't): no reticle added.")
        return None
    img, color, opacity, text = resolve(root, sight, style, sc.ft_reticle_color, sc.ft_reticle_image)
    if img is None:
        if log:
            log.warn(f"Reticle: {text}")
        return None
    unit = importer.import_scale()
    centre = (loc[0] * unit, -loc[1] * unit, loc[2] * unit)             # the importer mirrors Y
    ob = _plane("FT_Reticle", centre, sc.ft_reticle_size * unit / 2.0, mesh.users_collection[0] if mesh.users_collection
                else context.scene.collection)
    ob.parent = mesh
    mat = _material("FT_Reticle", img, color, sc.ft_reticle_glow, opacity)
    ob.data.materials.clear()
    ob.data.materials.append(mat)
    if log:
        log.info(f"Reticle: {text} on {mesh.name.split('.')[0]}")
    return ob


# ── UI ──

class FT_OT_weapon_reticle(bpy.types.Operator):
    """Put the reticle (style, colour, size and glow below) on the selected weapon's sight, or take it off with None"""
    bl_idname = "finals_texturer.weapon_reticle"
    bl_label = "Apply Reticle"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return any(o.get("ft_weapon") for o in context.selected_objects)

    def execute(self, context):
        from . import weapons
        from .ue_assets import Log
        objs = weapons.weapon_objects(context)
        if not objs:
            self.report({"ERROR"}, "Select a weapon imported with the Weapons tab")
            return {"CANCELLED"}
        sight = weapons.sight_by_id(objs[0]["ft_weapon"], objs[0].get("ft_weapon_sight", ""))
        log = Log()
        ob = apply(context, objs, sight, log)
        for line in log.lines:
            self.report({"WARNING" if line.startswith("WARNING") else "INFO"}, line.replace("WARNING: ", ""))
        if ob is None and context.scene.ft_reticle_style != "NONE":
            return {"CANCELLED"}
        return {"FINISHED"}


def draw(layout, context):
    sc = context.scene
    box = layout.box()
    box.prop(sc, "ft_reticle_style", text="Reticle")
    if sc.ft_reticle_style not in ("NONE", "GAME"):
        row = box.row(align=True)
        row.prop(sc, "ft_reticle_color", text="")
        row.prop(sc, "ft_reticle_size", text="Size")
    elif sc.ft_reticle_style == "GAME":
        box.prop(sc, "ft_reticle_size", text="Size")
    if sc.ft_reticle_style == "CUSTOM":
        box.prop(sc, "ft_reticle_image", text="")
    if sc.ft_reticle_style != "NONE":
        box.prop(sc, "ft_reticle_glow", text="Glow")
    box.operator(FT_OT_weapon_reticle.bl_idname, icon="RESTRICT_VIEW_OFF")


def register():
    bpy.utils.register_class(FT_OT_weapon_reticle)
    S = bpy.types.Scene
    S.ft_reticle_style = EnumProperty(
        name="Reticle", items=STYLES, default="NONE",
        description="A reticle for optics (red dots, reflex, holographic): added when you import a weapon or press "
                    "Apply Reticle. The game draws it on screen only while aiming, so here it is a glowing shape in "
                    "the sight's window")
    S.ft_reticle_color = FloatVectorProperty(name="Colour", subtype="COLOR", size=3, min=0.0, max=1.0,
                                             default=(1.0, 0.85, 0.2))
    S.ft_reticle_size = FloatProperty(name="Size", default=1.2, min=0.05, max=8.0, unit="NONE",
                                      description="Edge of the reticle's square in cm (game size)")
    S.ft_reticle_glow = FloatProperty(name="Glow", default=8.0, min=0.2, max=100.0,
                                      description="Emission strength: higher is brighter and shows up better in "
                                                  "bright scenes")
    S.ft_reticle_image = StringProperty(name="Image", subtype="FILE_PATH",
                                        description="Image for the custom reticle: white on black, or with "
                                                    "transparency (a PNG works well)")


def unregister():
    for p in ("ft_reticle_image", "ft_reticle_glow", "ft_reticle_size", "ft_reticle_color", "ft_reticle_style"):
        delattr(bpy.types.Scene, p)
    bpy.utils.unregister_class(FT_OT_weapon_reticle)
