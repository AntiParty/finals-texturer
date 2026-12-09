"""Lobby tab: the game's home screen as a stage for your own character.

The home screen is a stage: a glossy dark floor, a wall of cyan LEDs with the Finals logo drawn on it, a grid of white
star lights, some haze, and a camera that looks at the character. data/lobby.json (built by dev_tools/build_lobby.py)
lists what the game places (the stage meshes, the five backdrop layers, the lights) and where the character stands.

Build Lobby imports the stage meshes (exported with Export Now) at their game positions and builds what the game
draws with shaders Cycles can't run, from the game's material settings: the LED screen, the logo (a mask texture drawn
as 360 LEDs), the star lights, the faint grid, two fog layers, the floor LED ring. Then it adds the home screen's camera
(Lobby Camera, the Play camera: 38 mm, looking at the character), the game's lights, a key / fill / rim light for the
character, a black world and a glow (bloom) like the game's.

The character's spot is the world origin, facing -Y: the way a character imports. Put your character there, or use
Move Lobby to Character to bring the lobby to a character that is somewhere else. The stage is parented to an empty
(Lobby) so it moves as one.
"""

import json
import math
import os

import bmesh
import bpy
from bpy.props import BoolProperty
from mathutils import Matrix, Vector

from . import importer, posing, ui, weapons
from .ue_assets import Log

_FILE = os.path.join(os.path.dirname(__file__), "data", "lobby.json")
_ctx = {"root": lambda context: "", "report": None}
_cat = {}
FRAME = "Lobby"                      # the empty: the character's spot (origin of the character's frame)
STAGE = "Lobby Stage"                # the stage, in game space, parented to FRAME
COLL = "Finals Lobby"
PREV = "ft_lobby_prev"               # scene custom property: what Remove puts back
LOGO = "Discovery/Content/Discovery/Textures/Sponsors/THEFINALS/Misc/T_THEFINALS_01_IconStroke_A"
NOISE = "Discovery/Content/Discovery/Effects/Textures/Noises/T_FX_Noise_07"


def _root(context):
    return _ctx["root"](context)


def clear_cache():
    _cat.clear()


def catalog():
    if not _cat:
        try:
            with open(_FILE, encoding="utf-8") as fh:
                _cat.update(json.load(fh))
        except (OSError, ValueError):
            _cat.update({"placements": [], "lights": [], "files": []})
    return _cat


def _file(root, game_path, exts):
    base = os.path.join(root, *game_path.split("/"))
    for e in exts:
        if os.path.isfile(base + e):
            return base + e
    return ""


def mesh_file(root, object_path):
    p = object_path.split(".")[0]
    p = "Discovery/Content/" + p[len("/Game/"):] if p.startswith("/Game/") else p.lstrip("/")
    return _file(root, p, (".pskx", ".psk"))


def missing_files(root):
    """The files Export Now should fetch: the stage meshes, the two textures and the back floor's material."""
    out = []
    for g in catalog().get("files", []):
        base = g[:-len(".uasset")] if g.endswith(".uasset") else g
        if not _file(root, base, (".pskx", ".psk", ".png", ".json")):
            out.append(g)
    return out


def frame_object():
    return bpy.data.objects.get(FRAME)


# ── shaders of the layers ───────────────────────────────────────────────────

def _material(name):
    m = bpy.data.materials.get(name)
    if m is not None:
        bpy.data.materials.remove(m)
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    if hasattr(m, "surface_render_method"):
        m.surface_render_method = "BLENDED"
    return m, nt, nt.nodes.new("ShaderNodeOutputMaterial")


def _m(nt, op, a, b=None, c=None, clamp=False):
    n = nt.nodes.new("ShaderNodeMath")
    n.operation = op
    n.use_clamp = clamp
    for i, v in enumerate((a, b, c)):
        if v is None:
            continue
        if isinstance(v, (int, float)):
            n.inputs[i].default_value = v
        else:
            nt.links.new(v, n.inputs[i])
    return n.outputs[0]


def _additive(nt, color, strength, mask, out):
    """Emission added over what is behind it: Add Shader(Emission, Transparent); mask = how much."""
    em = nt.nodes.new("ShaderNodeEmission")
    em.inputs["Color"].default_value = tuple(color) + (1.0,)
    nt.links.new(_m(nt, "MULTIPLY", mask, strength), em.inputs["Strength"])
    add = nt.nodes.new("ShaderNodeAddShader")
    nt.links.new(em.outputs[0], add.inputs[0])
    nt.links.new(nt.nodes.new("ShaderNodeBsdfTransparent").outputs[0], add.inputs[1])
    nt.links.new(add.outputs[0], out.inputs["Surface"])


def _uv(nt):
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(nt.nodes.new("ShaderNodeTexCoord").outputs["UV"], sep.inputs[0])
    return sep.outputs["X"], sep.outputs["Y"]


def _cell(nt, u, v, nu, nv):
    """(centre u, centre v, random 0..1, distance from the centre in cells) of the LED cell a point is in."""
    fu, fv = _m(nt, "MULTIPLY", u, nu), _m(nt, "MULTIPLY", v, nv)
    cu = _m(nt, "ADD", _m(nt, "FLOOR", fu), 0.5)
    cv = _m(nt, "ADD", _m(nt, "FLOOR", fv), 0.5)
    du, dv = _m(nt, "SUBTRACT", fu, cu), _m(nt, "SUBTRACT", fv, cv)
    dist = _m(nt, "SQRT", _m(nt, "ADD", _m(nt, "MULTIPLY", du, du), _m(nt, "MULTIPLY", dv, dv)))
    w = nt.nodes.new("ShaderNodeTexWhiteNoise")
    w.noise_dimensions = "2D"
    comb = nt.nodes.new("ShaderNodeCombineXYZ")
    nt.links.new(cu, comb.inputs[0])
    nt.links.new(cv, comb.inputs[1])
    nt.links.new(comb.outputs[0], w.inputs["Vector"])
    return _m(nt, "DIVIDE", cu, nu), _m(nt, "DIVIDE", cv, nv), w.outputs["Value"], dist


def _disc(nt, dist, radius, soft=0.12):
    return _m(nt, "SUBTRACT", 1.0, _m(nt, "DIVIDE", _m(nt, "SUBTRACT", dist, radius - soft), soft * 2, clamp=True))


def _image(nt, root, game_path):
    t = nt.nodes.new("ShaderNodeTexImage")
    f = _file(root, game_path, (".png",))
    if f:
        t.image = bpy.data.images.load(f, check_existing=True)
        t.image.colorspace_settings.name = "Non-Color"
    return t


def screen_material():
    """M_FrontendScreen_Reforge: a see-through LED panel, ColorA (dark teal) rising to ColorB (blue)."""
    m, nt, out = _material("FT Lobby Screen")
    u, v = _uv(nt)
    _cu, _cv, _r, dist = _cell(nt, u, v, 700.0, 262.0)
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].color = (0.0, 0.059728, 0.135417, 1.0)
    ramp.color_ramp.elements[1].color = (0.0, 0.368751, 1.0, 1.0)
    nt.links.new(v, ramp.inputs["Fac"])
    em = nt.nodes.new("ShaderNodeEmission")
    nt.links.new(ramp.outputs[0], em.inputs["Color"])
    nt.links.new(_m(nt, "MULTIPLY", _disc(nt, dist, 0.38), 1.1), em.inputs["Strength"])
    add = nt.nodes.new("ShaderNodeAddShader")
    nt.links.new(em.outputs[0], add.inputs[0])
    nt.links.new(nt.nodes.new("ShaderNodeBsdfTransparent").outputs[0], add.inputs[1])
    nt.links.new(add.outputs[0], out.inputs["Surface"])
    return m


def title_material(root):
    """M_Frontend_TitleLED: the Finals logo (a mask texture) drawn with 360 cyan LEDs."""
    m, nt, out = _material("FT Lobby Logo")
    u, v = _uv(nt)
    cu, cv, _r, dist = _cell(nt, u, v, 360.0, 360.0)
    comb = nt.nodes.new("ShaderNodeCombineXYZ")
    nt.links.new(cu, comb.inputs[0])
    nt.links.new(cv, comb.inputs[1])
    tex = _image(nt, root, LOGO)
    tex.interpolation, tex.extension = "Closest", "CLIP"
    nt.links.new(comb.outputs[0], tex.inputs["Vector"])
    mask = nt.nodes.new("ShaderNodeSeparateColor")
    nt.links.new(tex.outputs["Color"], mask.inputs[0])
    lit = _m(nt, "MULTIPLY", _m(nt, "MULTIPLY", mask.outputs[0], 1.8, clamp=True), _disc(nt, dist, 0.40))
    _additive(nt, (0.0, 0.865, 1.0), 0.6, lit, out)
    return m


def lights_material():
    """MI_Frontend_HomeScreenLights: a grid of white-blue points, a few left dark."""
    m, nt, out = _material("FT Lobby Stars")
    u, v = _uv(nt)
    _cu, _cv, rnd, dist = _cell(nt, u, v, 32.0, 32.0)
    lit = _m(nt, "MULTIPLY", _disc(nt, dist, 0.04, 0.05), _m(nt, "GREATER_THAN", rnd, 0.15))
    _additive(nt, (0.646, 0.767, 1.0), 14.0, lit, out)
    return m


def grid_material():
    """MI_Frontend_HomeScreenGrid: a very faint line grid."""
    m, nt, out = _material("FT Lobby Grid")
    u, v = _uv(nt)
    lu = _m(nt, "LESS_THAN", _m(nt, "FRACT", _m(nt, "MULTIPLY", u, 17.0)), 0.012 * 17.0)
    lv = _m(nt, "LESS_THAN", _m(nt, "FRACT", _m(nt, "MULTIPLY", v, 17.0)), 0.012 * 17.0)
    _additive(nt, (0.2, 0.5, 1.0), 0.6, _m(nt, "MAXIMUM", lu, lv), out)
    return m


def haze_material(name, root, color, strength, scale, bottom_fade):
    """Additive smoke: the game's noise texture, strongest at the bottom of the plane, faded at its sides."""
    m, nt, out = _material(name)
    u, v = _uv(nt)
    tex = _image(nt, root, NOISE)
    comb = nt.nodes.new("ShaderNodeCombineXYZ")
    nt.links.new(_m(nt, "MULTIPLY", u, scale), comb.inputs[0])
    nt.links.new(_m(nt, "MULTIPLY", v, scale * 0.5), comb.inputs[1])
    nt.links.new(comb.outputs[0], tex.inputs["Vector"])
    nsep = nt.nodes.new("ShaderNodeSeparateColor")
    nt.links.new(tex.outputs["Color"], nsep.inputs[0])
    fade = _m(nt, "MULTIPLY", _m(nt, "SUBTRACT", 1.0, v, clamp=True), bottom_fade)
    edge = _m(nt, "MULTIPLY", u, _m(nt, "SUBTRACT", 1.0, u), clamp=True)
    edge = _m(nt, "MULTIPLY", edge, 4.0, clamp=True)
    _additive(nt, color, strength, _m(nt, "MULTIPLY", _m(nt, "MULTIPLY", nsep.outputs[0], fade), edge), out)
    return m


def floor_led_material():
    """M_Frontend_FloorLED: cyan emission fading out from the middle."""
    m, nt, out = _material("FT Lobby Floor LED")
    tc = nt.nodes.new("ShaderNodeTexCoord")
    mp = nt.nodes.new("ShaderNodeMapping")
    mp.inputs["Location"].default_value = (-0.5, -0.5, 0)
    nt.links.new(tc.outputs["UV"], mp.inputs["Vector"])
    vg = nt.nodes.new("ShaderNodeTexGradient")
    vg.gradient_type = "SPHERICAL"
    nt.links.new(mp.outputs[0], vg.inputs[0])
    fade = nt.nodes.new("ShaderNodeMapRange")
    nt.links.new(vg.outputs["Fac"], fade.inputs["Value"])
    fade.inputs["From Min"].default_value = 0.38
    fade.inputs["From Max"].default_value = 0.0
    em = nt.nodes.new("ShaderNodeEmission")
    em.inputs["Color"].default_value = (0.0, 0.451743, 0.66087, 1.0)
    nt.links.new(_m(nt, "MULTIPLY", fade.outputs[0], 3.0), em.inputs["Strength"])
    nt.links.new(em.outputs[0], out.inputs["Surface"])
    return m


def metal_material(name, color, metallic, roughness):
    m, nt, out = _material(name)
    if hasattr(m, "surface_render_method"):
        m.surface_render_method = "DITHERED"
    b = nt.nodes.new("ShaderNodeBsdfPrincipled")
    b.inputs["Base Color"].default_value = color
    b.inputs["Metallic"].default_value = metallic
    b.inputs["Roughness"].default_value = roughness
    nt.links.new(b.outputs[0], out.inputs["Surface"])
    return m


# ── building ───────────────────────────────────────────────────────────────

def _matrix(chain, unit):
    m = Matrix.Identity(4)
    for loc, rot, scale in chain:
        m = m @ weapons._ue_matrix(loc, rot, scale, unit)
    return m


def _plane_uv(me, m):
    """The engine's planes come without UVs: map them 0..1 as the camera sees them (u to the right, v up)."""
    wv = [m @ v.co for v in me.vertices]
    y0, y1 = min(v.y for v in wv), max(v.y for v in wv)
    z0, z1 = min(v.z for v in wv), max(v.z for v in wv)
    uvl = me.uv_layers.new(name="UVMap")
    for poly in me.polygons:
        for li in poly.loop_indices:
            w = wv[me.loops[li].vertex_index]
            uvl.data[li].uv = ((y1 - w.y) / max(y1 - y0, 1e-6), (w.z - z0) / max(z1 - z0, 1e-6))


def _plane(name, unit, m):
    bm = bmesh.new()
    bmesh.ops.create_grid(bm, x_segments=1, y_segments=1, size=50.0 * unit)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    _plane_uv(me, m)
    return bpy.data.objects.new(name, me)


def _srgb_lin(c):
    c /= 255.0
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _kelvin_rgb(k):
    t = k / 100.0
    r = 255.0 if t <= 66 else 329.698727446 * ((t - 60) ** -0.1332047592)
    g = 99.4708025861 * math.log(t) - 161.1195681661 if t <= 66 else 288.1221695283 * ((t - 60) ** -0.0755148492)
    b = 255.0 if t >= 66 else (0.0 if t <= 19 else 138.5177312231 * math.log(t - 10) - 305.0447927307)
    rgb = [_srgb_lin(min(max(v, 0.0), 255.0)) for v in (r, g, b)]
    mx = max(rgb) or 1.0
    return [v / mx for v in rgb]


def _lumens(l):
    i = float(l.get("Intensity", 8.0 if l["kind"] != "RectLightComponent" else 4.0))
    units = (l.get("IntensityUnits") or "").split("::")[-1]
    if units == "Lumens":
        return i
    if units == "Candelas":
        return i * 4 * math.pi
    if units == "EV":
        return (2 ** i) * 1.2 * 4 * math.pi
    return i / 16.0 * 4 * math.pi


def _game_lights(cat, unit, stage, coll):
    n = 0
    for l in cat.get("lights", []):
        kind = {"PointLightComponent": "POINT", "SpotLightComponent": "SPOT", "RectLightComponent": "AREA",
                "DirectionalLightComponent": "SUN"}.get(l["kind"])
        if kind is None:
            continue
        ld = bpy.data.lights.new(l["actor"], kind)
        col = l.get("LightColor") or {"R": 255, "G": 255, "B": 255}
        rgb = [_srgb_lin(col.get(k, 255)) for k in ("R", "G", "B")]
        if l.get("bUseTemperature") and l.get("Temperature"):
            rgb = [a * b for a, b in zip(rgb, _kelvin_rgb(l["Temperature"]))]
        ld.color = rgb
        # Blender's falloff counts one unit as a metre: a stage in centimetres or in metres needs the same light
        ld.energy = (float(l.get("Intensity", 10.0)) if kind == "SUN" else _lumens(l) / 683.0 * 4 * math.pi) \
            * unit * unit
        if kind in ("POINT", "SPOT"):
            ld.shadow_soft_size = float(l.get("SourceRadius", 0.0)) * unit
        if kind == "SPOT":
            outer, inner = float(l.get("OuterConeAngle", 44.0)), float(l.get("InnerConeAngle", 0.0))
            ld.spot_size = math.radians(min(2 * outer, 179.0))
            ld.spot_blend = max(0.0, min(1.0, 1.0 - inner / outer)) if outer > 0 else 0.15
        if kind == "AREA":
            ld.shape = "RECTANGLE"
            ld.size, ld.size_y = float(l.get("SourceHeight", 64.0)) * unit, float(l.get("SourceWidth", 64.0)) * unit
        if l.get("AttenuationRadius") and hasattr(ld, "use_custom_distance"):
            ld.use_custom_distance = True
            ld.cutoff_distance = float(l["AttenuationRadius"]) * unit
        ob = bpy.data.objects.new(l["actor"], ld)
        coll.objects.link(ob)
        ob.parent = stage
        loc, rot, _s = _matrix(l["chain"], unit).decompose()
        ob.matrix_basis = Matrix.LocRotScale(loc, rot, None) @ Matrix.Rotation(math.radians(-90), 4, "Y")
        n += 1
    return n


def _character_lights(frame, coll, unit):
    """Key, cyan fill and rim for the character (the game's own stage lights barely reach it here)."""
    target = bpy.data.objects.new("Lobby light target", None)
    coll.objects.link(target)
    target.parent = frame
    target.location = (0, 0, 135 * unit)
    out = []
    for name, loc, power, color, size in (("Lobby key", (-170, -300, 230), 240000, (1.0, 0.95, 0.9), 200),
                                          ("Lobby fill (cyan)", (260, -260, 110), 100000, (0.35, 0.8, 1.0), 220),
                                          ("Lobby rim", (0, 200, 260), 90000, (0.6, 0.9, 1.0), 150)):
        ld = bpy.data.lights.new(name, "AREA")
        ld.energy, ld.color, ld.size = power * unit * unit, color, size * unit
        lo = bpy.data.objects.new(name, ld)
        coll.objects.link(lo)
        lo.parent = frame
        lo.location = Vector(loc) * unit
        tc = lo.constraints.new("TRACK_TO")
        tc.target, tc.track_axis, tc.up_axis = target, "TRACK_NEGATIVE_Z", "UP_Y"
        out.append(lo)
    return out + [target]


def _bloom(scene, on):
    """The game's glow: a Bloom glare in the compositor."""
    try:
        if hasattr(scene, "compositing_node_group"):                    # Blender 5
            if not on:
                scene.compositing_node_group = None
                return
            ng = bpy.data.node_groups.get("Lobby bloom") or bpy.data.node_groups.new("Lobby bloom", "CompositorNodeTree")
            if not ng.nodes:
                ng.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
                rl, gl, go = (ng.nodes.new(t) for t in ("CompositorNodeRLayers", "CompositorNodeGlare", "NodeGroupOutput"))
                for k, val in (("Type", "Bloom"), ("Quality", "High"), ("Threshold", 1.0), ("Strength", 0.25),
                               ("Size", 0.5)):
                    if k in gl.inputs:
                        gl.inputs[k].default_value = val
                ng.links.new(rl.outputs["Image"], gl.inputs["Image"])
                ng.links.new(gl.outputs["Image"], go.inputs[0])
            scene.compositing_node_group = ng
        else:                                                           # Blender 4
            scene.use_nodes = on
            if on:
                nt = scene.node_tree
                nt.nodes.clear()
                rl, gl = nt.nodes.new("CompositorNodeRLayers"), nt.nodes.new("CompositorNodeGlare")
                cm = nt.nodes.new("CompositorNodeComposite")
                gl.glare_type, gl.threshold, gl.mix, gl.size = "BLOOM", 1.0, -0.5, 6
                nt.links.new(rl.outputs["Image"], gl.inputs["Image"])
                nt.links.new(gl.outputs["Image"], cm.inputs["Image"])
    except (RuntimeError, AttributeError, TypeError, KeyError):
        pass


def _on_bloom(self, context):
    if frame_object() is not None:
        _bloom(context.scene, self.ft_lobby_bloom)


def _on_lights(self, context):
    for o in bpy.data.objects:
        if o.name.startswith(("Lobby key", "Lobby fill", "Lobby rim")):
            o.hide_render = o.hide_viewport = not self.ft_lobby_lights


def _unit_for(context):
    """Blender units per game centimetre: taken from the selected character's height (about 1.8 m or 180 cm), so the
    lobby matches it whichever Size the character was imported with; the add-on's Size setting when none is selected."""
    body, _rig = posing.find_target(context)
    if body is None:
        return importer.import_scale()
    return 1.0 if body.dimensions.z > 20.0 else 0.01


def build(context, log):
    """Build the lobby in the scene. Returns the number of objects, or -1 when the stage isn't exported."""
    cat, root, sc = catalog(), _root(context), context.scene
    if missing_files(root):
        return -1
    unit = _unit_for(context)
    spot = Vector(cat.get("spot", (420.0, 0.0, 0.0))) * unit
    coll = bpy.data.collections.new(COLL)
    sc.collection.children.link(coll)
    frame = bpy.data.objects.new(FRAME, None)
    frame.empty_display_type, frame.empty_display_size = "ARROWS", 60.0 * unit
    coll.objects.link(frame)
    frame["ft_unit"] = unit
    stage = bpy.data.objects.new(STAGE, None)
    stage.empty_display_type, stage.empty_display_size = "PLAIN_AXES", 60.0 * unit
    coll.objects.link(stage)
    stage.parent = frame
    # game space -> the character's frame: the spot becomes the origin and the camera side becomes -Y
    stage.matrix_basis = Matrix.Rotation(math.radians(90), 4, "Z") @ Matrix.Translation(-spot)
    prev = {"engine": sc.render.engine, "view": sc.view_settings.view_transform, "look": sc.view_settings.look,
            "camera": sc.camera.name if sc.camera else "", "world": sc.world.name if sc.world else "",
            "res": [sc.render.resolution_x, sc.render.resolution_y]}
    sc[PREV] = json.dumps(prev)

    mats = {"MI_Frontend_HomeScreenGrid": grid_material(), "MI_Frontend_HomeScreenLights": lights_material(),
            "MI_Frontend_TitleLED": title_material(root),
            "MI_FogPlane_Background": haze_material("FT Lobby Fog", root, (0.179, 0.283, 0.596), 0.25, 3.0, 2.0),
            "MI_FakeFog_03": haze_material("FT Lobby Haze", root, (0.015, 0.42, 0.922), 0.06, 4.0, 1.5)}
    floor = metal_material("FT Lobby Floor", (0.046615, 0.04323, 0.05, 1.0), 0.9, 0.28)
    by_mesh = {"SM_FrontendStage_Wall_01": screen_material(),
               "SM_BackgroundStage_S12_Circle": floor_led_material(),
               "SM_Floor_Stage_S05": floor,
               "SM_BackgroundStage_S12_Scaffold": metal_material("FT Lobby Scaffold", (0.05, 0.05, 0.06, 1.0), 0.8, 0.4)}
    imported, used, n = {}, set(), 0
    for p in cat.get("placements", []):
        m = _matrix(p["chain"], unit)
        name = p["mesh"].rsplit("/", 1)[-1].split(".")[0]
        if p["mesh"].startswith("/Engine/BasicShapes/Plane"):
            key = next((k for k in mats if any(k in (x or "") for x in p["materials"])), None)
            if key is None:
                continue
            ob = _plane(f"Lobby {key}", unit, m)
            ob.data.materials.append(mats[key])
            ob.visible_shadow = False
            objs = [ob]
        else:
            if name not in imported:
                f = mesh_file(root, p["mesh"])
                if not f:
                    continue
                try:
                    made = importer.import_psk(f, log)
                except RuntimeError as err:
                    log.warn(f"{name}: {err}")
                    continue
                meshes = []
                for o in made:
                    if o.type == "MESH":
                        for md in [x for x in o.modifiers if x.type == "ARMATURE"]:
                            o.modifiers.remove(md)
                        o.parent = None
                        if abs(unit / importer.import_scale() - 1.0) > 1e-9:   # the importer's Size differs from the character's
                            o.data.transform(Matrix.Scale(unit / importer.import_scale(), 4))
                        meshes.append(o)
                    else:
                        bpy.data.objects.remove(o)
                for o in meshes:
                    if name in by_mesh:
                        o.data.materials.clear()
                        o.data.materials.append(by_mesh[name])
                    else:                                    # the stage's back floor keeps the game's own material
                        try:
                            importer.apply_to_object(o, root, "NONE", log,
                                                     slot_overrides={i: x for i, x in enumerate(p["materials"]) if x})
                        except (RuntimeError, KeyError, ValueError, OSError):
                            pass
                        if not any(s.material for s in o.material_slots):
                            o.data.materials.append(floor)
                imported[name] = meshes
            objs = []
            for o in imported[name]:
                objs.append(o.copy() if name in used else o)      # linked copies share the mesh and its materials
            used.add(name)
        for ob in objs:
            for c in list(ob.users_collection):
                c.objects.unlink(ob)
            coll.objects.link(ob)
            ob.parent = stage
            ob.matrix_parent_inverse = Matrix.Identity(4)
            ob.matrix_basis = m
            n += 1
    n += _game_lights(cat, unit, stage, coll)
    n += len(_character_lights(frame, coll, unit))

    # the home screen's camera: 38 mm, looking at the character
    c = cat.get("camera", {})
    cam = bpy.data.objects.new("Lobby Camera", bpy.data.cameras.new("Lobby Camera"))
    coll.objects.link(cam)
    cam.parent = stage
    eye, target = Vector(c.get("loc", (40.07, 0, 79.33))) * unit, Vector(c.get("target", (420, 0, 140))) * unit
    cam.data.lens, cam.data.sensor_fit, cam.data.sensor_width = c.get("lens", 38.0), "HORIZONTAL", c.get("sensor", 23.76)
    cam.data.clip_start, cam.data.clip_end = 5.0 * unit, 200000.0 * unit
    cam.matrix_basis = Matrix.LocRotScale(eye, (target - eye).to_track_quat("-Z", "Y"), None)
    sc.camera = cam
    sc.render.resolution_x, sc.render.resolution_y = 1920, 1080
    world = bpy.data.worlds.new("Lobby")
    world.use_nodes = True
    bg = world.node_tree.nodes["Background"]
    bg.inputs[0].default_value, bg.inputs[1].default_value = (0, 0, 0, 1), 0.0
    sc.world = world
    sc.render.engine = "CYCLES"
    sc.view_settings.view_transform, sc.view_settings.look = "Standard", "None"
    _bloom(sc, sc.ft_lobby_bloom)
    _on_lights(sc, context)
    return n


def remove(context):
    sc = context.scene
    coll = bpy.data.collections.get(COLL)
    if coll is not None:
        datas = []
        for o in list(coll.objects):
            if o.data is not None:
                datas.append((type(o.data), o.data.name))
            bpy.data.objects.remove(o)
        libs = {bpy.types.Mesh: bpy.data.meshes, bpy.types.Light: bpy.data.lights, bpy.types.Camera: bpy.data.cameras}
        for kind, name in datas:
            lib = next((l for k, l in libs.items() if issubclass(kind, k)), None)
            item = lib.get(name) if lib is not None else None
            if item is not None and item.users == 0:
                lib.remove(item)
        bpy.data.collections.remove(coll)
    for m in [m for m in bpy.data.materials if m.name.startswith("FT Lobby") and m.users == 0]:
        bpy.data.materials.remove(m)
    try:
        prev = json.loads(sc.get(PREV, "{}"))
    except ValueError:
        prev = {}
    if prev:
        sc.render.engine = prev.get("engine", sc.render.engine)
        sc.view_settings.view_transform = prev.get("view", sc.view_settings.view_transform)
        sc.view_settings.look = prev.get("look", sc.view_settings.look)
        sc.camera = bpy.data.objects.get(prev.get("camera", "")) or sc.camera
        sc.world = bpy.data.worlds.get(prev.get("world", "")) or sc.world
        sc.render.resolution_x, sc.render.resolution_y = prev.get("res", (1920, 1080))
        del sc[PREV]
    _bloom(sc, False)
    w = bpy.data.worlds.get("Lobby")
    if w is not None and w.users == 0:
        bpy.data.worlds.remove(w)


# ── operators ─────────────────────────────────────────────────────────────

class FT_OT_lobby_build(bpy.types.Operator):
    """Build the game's home-screen stage in the scene: LED wall with the Finals logo, star lights, floor, haze, the
    home screen's camera and lights. Your character goes at the world origin, facing -Y"""
    bl_idname = "finals_texturer.lobby_build"
    bl_label = "Build Lobby"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        if frame_object() is not None:
            remove(context)
        log = Log()
        n = build(context, log)
        if n < 0:
            self.report({"ERROR"}, "The stage isn't exported yet: use Export Now")
            return {"CANCELLED"}
        self.report({"INFO"}, f"Lobby built: {n} objects. Put your character at the world origin, facing -Y")
        return {"FINISHED"}


class FT_OT_lobby_remove(bpy.types.Operator):
    """Remove the lobby and put the render settings, world and camera back as they were"""
    bl_idname = "finals_texturer.lobby_remove"
    bl_label = "Remove Lobby"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        remove(context)
        return {"FINISHED"}


class FT_OT_lobby_camera(bpy.types.Operator):
    """Look through the lobby's camera (the home screen's own framing)"""
    bl_idname = "finals_texturer.lobby_camera"
    bl_label = "Look Through Lobby Camera"

    def execute(self, context):
        cam = bpy.data.objects.get("Lobby Camera")
        if cam is None:
            self.report({"ERROR"}, "Build the lobby first")
            return {"CANCELLED"}
        context.scene.camera = cam
        for area in context.screen.areas:
            if area.type == "VIEW_3D":
                area.spaces.active.region_3d.view_perspective = "CAMERA"
                break
        return {"FINISHED"}


class FT_OT_lobby_to_character(bpy.types.Operator):
    """Move the lobby to the selected character: its spot, direction and floor become the character's"""
    bl_idname = "finals_texturer.lobby_to_character"
    bl_label = "Move Lobby to Character"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        frame = frame_object()
        body, _rig = posing.find_target(context)
        if frame is None or body is None:
            self.report({"ERROR"}, "Build the lobby, then select a character (body, head or clothing)")
            return {"CANCELLED"}
        if abs(frame.get("ft_unit", 0.0) - _unit_for(context)) > 1e-9:      # the character's size differs from the lobby's
            remove(context)
            build(context, Log())
            frame = frame_object()
        top = body
        while top.parent is not None:
            top = top.parent
        frame.location = top.matrix_world.translation
        frame.rotation_euler = (0.0, 0.0, top.matrix_world.to_euler().z)
        self.report({"INFO"}, f"Lobby moved to '{top.name}'")
        return {"FINISHED"}


class FT_OT_lobby_reset(bpy.types.Operator):
    """Put the lobby back at the world origin"""
    bl_idname = "finals_texturer.lobby_reset"
    bl_label = "Lobby to Origin"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        frame = frame_object()
        if frame is not None:
            frame.location, frame.rotation_euler = (0.0, 0.0, 0.0), (0.0, 0.0, 0.0)
        return {"FINISHED"}


# ── UI ─────────────────────────────────────────────────────────────────────

def _draw_options(col, context):
    col.prop(context.scene, "ft_lobby_bloom")
    col.prop(context.scene, "ft_lobby_lights")


def draw(layout, context):
    root = _root(context)
    cat = catalog()
    if not cat.get("placements"):
        layout.label(text="No lobby data found", icon="ERROR")
        return
    missing = missing_files(root)
    ui.draw_status(layout, 0 if missing else 2, "Lobby not exported" if missing else "Lobby exported",
                   export=cat["files"], what="the lobby")
    built = frame_object() is not None
    col = layout.column(align=True)
    col.scale_y = 1.3
    col.operator(FT_OT_lobby_build.bl_idname, text="Rebuild Lobby" if built else "Build Lobby", icon="WORLD")
    if built:
        box = layout.box()
        box.label(text="Your character: world origin, facing -Y", icon="ARMATURE_DATA")
        box.label(text="or move the lobby to it:")
        box.operator(FT_OT_lobby_to_character.bl_idname, icon="SNAP_ON")
        box.operator(FT_OT_lobby_reset.bl_idname, icon="LOOP_BACK")
        layout.operator(FT_OT_lobby_camera.bl_idname, icon="VIEW_CAMERA")
        layout.operator(FT_OT_lobby_remove.bl_idname, icon="TRASH")
        layout.label(text="Render with Cycles (set up for you)", icon="INFO")
    ui.draw_options(layout, context, "LOBBY", lambda c: _draw_options(c, context))


CLASSES = (FT_OT_lobby_build, FT_OT_lobby_remove, FT_OT_lobby_camera, FT_OT_lobby_to_character, FT_OT_lobby_reset)


def register(root_getter, report):
    _ctx.update(root=root_getter, report=report)
    for c in CLASSES:
        bpy.utils.register_class(c)
    bpy.types.Scene.ft_lobby_bloom = BoolProperty(
        name="Glow", default=True, update=_on_bloom,
        description="Bloom like the game's: the LEDs and stars glow (a compositor effect, only in renders)")
    bpy.types.Scene.ft_lobby_lights = BoolProperty(
        name="Character lights", default=True, update=_on_lights,
        description="A key, a cyan fill and a rim light for the character (the game's own stage lights barely reach it)")


def unregister():
    del bpy.types.Scene.ft_lobby_lights
    del bpy.types.Scene.ft_lobby_bloom
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
