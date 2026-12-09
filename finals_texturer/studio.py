"""Studio tab: lights, camera and a backdrop for thumbnails and posts, then one click to render.

Select what you want in the picture (or leave nothing selected to shoot everything visible) and press Render.
The studio is a small set of ordinary Blender objects in the collection "FT Studio" (a camera and four area
lights), plus a world for the backdrop, so you can still move or tweak anything by hand. Remove Studio takes it all
away and puts your render settings back.

How it works (nothing here depends on the game's units; sizes follow the subject):
* the subject's bounding box, from the evaluated objects (so posed rigs count as posed), gives a centre and a
  radius R;
* the camera sits at the chosen angle (azimuth is measured from the front, -Y, which is the way imported items
  face) and its distance is searched so that every corner of the box lands inside the "Fill" share of the frame,
  using Blender's own projection (so lens, aspect and shift are all respected);
* lights are placed in the camera's frame (key top-left, fill right, two rims behind) at distances of a few R, with
  power proportional to R squared, so a ring and a full character light the same way;
* the backdrop is only seen by the camera (a Light Path "Is Camera Ray" mix in the world), so a dark or bright
  backdrop colour never changes how the subject is lit; "Transparent" uses a transparent film instead;
* "Subject on" moves the subject to a side with camera shift, leaving room for a title.
"""

import json
import math
import os
import tempfile

import bpy
import numpy as np
from bpy.props import BoolProperty, EnumProperty, FloatProperty, FloatVectorProperty, IntProperty, PointerProperty, \
    StringProperty
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Matrix, Vector

COLL = "FT Studio"
WORLD = "FT Studio World"
CAM = "FT_Studio_Cam"

FORMATS = {                                       # key: (width, height)
    "YT": (1280, 720), "HD": (1920, 1080), "SQUARE": (1080, 1080), "PORTRAIT": (1080, 1350),
}

# (key light colour, strength) per light: key, fill, rim right, rim left
MOODS = {
    "NEUTRAL": {"key": ((1.0, 0.96, 0.90), 1.0), "fill": ((0.85, 0.90, 1.0), 1.0),
                "rim_a": ((1.0, 0.92, 0.85), 1.0), "rim_b": ((0.85, 0.92, 1.0), 0.7)},
    "WARM": {"key": ((1.0, 0.80, 0.58), 1.0), "fill": ((0.62, 0.72, 1.0), 0.7),
             "rim_a": ((1.0, 0.62, 0.30), 1.4), "rim_b": ((1.0, 0.85, 0.6), 0.7)},
    "COOL": {"key": ((0.72, 0.86, 1.0), 1.0), "fill": ((0.90, 0.80, 1.0), 0.8),
             "rim_a": ((0.45, 0.75, 1.0), 1.4), "rim_b": ((0.75, 0.55, 1.0), 0.9)},
    "DRAMATIC": {"key": ((1.0, 0.90, 0.80), 0.55), "fill": ((0.35, 0.45, 1.0), 0.35),
                 "rim_a": ((1.0, 0.18, 0.12), 2.6), "rim_b": ((0.2, 0.45, 1.0), 2.0)},
}

# azimuth (degrees from the front, positive = camera moves to the item's left), elevation, lens factor
ANGLES = {"FRONT": (0.0, 6.0), "THREE_QUARTER": (32.0, 12.0), "HERO": (24.0, -9.0), "TOP": (18.0, 38.0)}

# base power per unit of R squared (watts in Blender's area-light units)
POWER = {"key": 2.6, "fill": 0.9, "rim_a": 2.0, "rim_b": 1.3}

_DIRS = np.array([(x, y, z) for x in (-1, 0, 1) for y in (-1, 0, 1) for z in (-1, 0, 1) if (x, y, z) != (0, 0, 0)],
                 dtype=np.float64)
_DIRS /= np.linalg.norm(_DIRS, axis=1)[:, None]



def _live(self, context):
    """Moving a slider re-fits the studio while it exists."""
    try:
        if bpy.data.collections.get(COLL) and context.scene.ft_studio is self:
            build(context, quiet=True)
    except RuntimeError:
        pass


class FT_StudioProps(bpy.types.PropertyGroup):
    show_pose: BoolProperty(name="Pose", default=True,
                            description="Show the posing controls (weapon stances, MVP poses, First Person)")
    camera: EnumProperty(
        name="Camera", default="STUDIO", update=_live,
        items=(("STUDIO", "Studio camera", "Fitted around the subject at the chosen angle"),
               ("FIRST_PERSON", "First-person camera", "The game's first-person camera from Set Up First Person; "
                "the studio still lights what it sees")))
    format: EnumProperty(
        name="Format", default="YT", update=_live,
        items=(("YT", "YouTube thumbnail 1280×720", "16:9"), ("HD", "Full HD 1920×1080", "16:9, larger"),
               ("SQUARE", "Square 1080×1080", "Posts and avatars"), ("PORTRAIT", "Portrait 1080×1350", "4:5")))
    backdrop: EnumProperty(
        name="Backdrop", default="TRANSPARENT", update=_live,
        items=(("TRANSPARENT", "Transparent", "A PNG with an alpha channel: put your own background behind it"),
               ("COLOR", "Solid colour", "One flat colour"),
               ("GRADIENT", "Glow", "A lighter centre fading to the edge colour")))
    color_a: FloatVectorProperty(name="Edge", subtype="COLOR", size=3, min=0.0, max=1.0, default=(0.05, 0.06, 0.09),
                                 update=_live, description="Backdrop colour (the edge colour of the glow)")
    color_b: FloatVectorProperty(name="Centre", subtype="COLOR", size=3, min=0.0, max=1.0, default=(0.40, 0.10, 0.12),
                                 update=_live, description="Colour of the glow behind the subject")
    mood: EnumProperty(
        name="Lighting", default="NEUTRAL", update=_live,
        items=(("NEUTRAL", "Neutral", "Even, clean light"), ("WARM", "Warm", "Orange light, cool shadows"),
               ("COOL", "Cool", "Blue and violet"), ("DRAMATIC", "Dramatic", "Soft key, strong red and blue rims")))
    angle: EnumProperty(
        name="Angle", default="THREE_QUARTER", update=_live,
        items=(("FRONT", "Front", "Straight on"), ("THREE_QUARTER", "Three-quarter", "A little from the side, a little above"),
               ("HERO", "Low hero", "From below: makes the subject look big"), ("TOP", "High", "From above")))
    side: EnumProperty(
        name="Subject on", default="CENTER", update=_live,
        items=(("LEFT", "Left", "Leaves the right side free for a title"), ("CENTER", "Centre", ""),
               ("RIGHT", "Right", "Leaves the left side free for a title")))
    fill: FloatProperty(name="Fill", default=0.82, min=0.4, max=0.98, update=_live,
                        description="How much of the picture the subject fills (the bigger, the closer the shot)")
    lens: FloatProperty(name="Lens (mm)", default=70.0, min=24.0, max=135.0, update=_live,
                        description="A long lens flattens (looks like a product shot), a short one exaggerates")
    isolate: BoolProperty(
        name="Hide the rest of the scene", default=True,
        description="While rendering, hide everything that isn't the subject or the studio (floors, props, old "
                    "lights), then show it again. Turn off to keep your own set or lighting in the picture")
    samples: IntProperty(name="Samples", default=64, min=1, max=1024,
                         description="Render quality: more is smoother and slower")
    folder: StringProperty(name="Folder", subtype="DIR_PATH", default="",
                           description="Where renders go. Empty: a 'thumbnails' folder next to the .blend file "
                                       "(or Pictures/Finals thumbnails when it isn't saved)")
    filename: StringProperty(name="Name", default="thumbnail",
                             description="Files are numbered: thumbnail_001.png, thumbnail_002.png…")


# ── subject ──

def subject_objects(context):
    """(objects, picked): the selected meshes (with children); else the visible items imported by this add-on,
    else every visible mesh outside the studio (floors and props are left out whenever there are items)."""
    picked = []
    for o in context.selected_objects:
        for x in [o, *o.children_recursive]:
            if x.type == "MESH" and not x.get("ft_studio") and x not in picked:
                picked.append(x)
    if picked:
        vis = [o for o in context.scene.objects if o.type == "MESH" and o.visible_get() and not o.get("ft_studio")]
        return _with_weapons(picked, vis), True
    visible = [o for o in context.scene.objects if o.type == "MESH" and o.visible_get() and not o.get("ft_studio")]
    ours = [o for o in visible if "ft_source_mesh" in o or "ft_outfit_skin" in o]       # imported by this add-on
    return _with_weapons(ours or visible, visible), False


def _with_weapons(objs, visible):
    """A posed character holds a weapon (a separate set of objects): it belongs in the picture and the framing."""
    if not any(o.get("ft_char_class") or o.get("ft_char_role") for o in objs):
        return objs
    extra = [o for o in visible if o.get("ft_weapon") and o not in objs]
    return objs + extra


def _points(objs):
    dg = bpy.context.evaluated_depsgraph_get()
    pts = []
    for o in objs:
        eo = o.evaluated_get(dg)
        mw = eo.matrix_world
        corners = [mw @ Vector(c) for c in eo.bound_box]
        try:
            # the evaluated (posed, deformed) vertices, cut down to the ones that stick out furthest in 26
            # directions: that is the shape's hull for framing, far tighter than the bounding box corners
            me = eo.to_mesh()
            n = len(me.vertices)
            if n == 0:                                            # nothing left of it (e.g. hidden by Arms only)
                eo.to_mesh_clear()
                continue
            co = np.empty(n * 3, dtype=np.float64)
            me.vertices.foreach_get("co", co)
            eo.to_mesh_clear()
            m = np.array(mw, dtype=np.float64)
            world = co.reshape(n, 3) @ m[:3, :3].T + m[:3, 3]
            idx = np.unique(np.argmax(world @ _DIRS.T, axis=0))
            pts += [Vector(world[i]) for i in idx]
        except (RuntimeError, ValueError):
            pts += corners                                        # no mesh data to read: the box will do
    return pts


def _sphere(pts):
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    centre = (lo + hi) / 2
    return centre, max(max((p - centre).length for p in pts), 1e-6)


# ── studio objects ──

def _collection(scene):
    coll = bpy.data.collections.get(COLL)
    if coll is None:
        coll = bpy.data.collections.new(COLL)
    if COLL not in scene.collection.children:
        scene.collection.children.link(coll)
    return coll


def _object(coll, name, data):
    ob = bpy.data.objects.get(name)
    if ob is None or ob.type != data_type(data):
        if ob is not None:
            bpy.data.objects.remove(ob)
        ob = bpy.data.objects.new(name, data)
    elif ob.data is not data:
        ob.data = data
    if ob.name not in coll.objects:
        coll.objects.link(ob)
    ob["ft_studio"] = True
    return ob


def data_type(data):
    return "CAMERA" if isinstance(data, bpy.types.Camera) else "LIGHT"


def _eevee():
    items = [e.identifier for e in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items]
    return "BLENDER_EEVEE_NEXT" if "BLENDER_EEVEE_NEXT" in items else "BLENDER_EEVEE"


def _save_prev(scene):
    if "ft_studio_prev" in scene:
        return
    r = scene.render
    scene["ft_studio_prev"] = json.dumps({
        "engine": r.engine, "x": r.resolution_x, "y": r.resolution_y, "pct": r.resolution_percentage,
        "transparent": r.film_transparent, "world": scene.world.name if scene.world else "",
        "camera": scene.camera.name if scene.camera else "", "transform": scene.view_settings.view_transform,
        "fmt": r.image_settings.file_format, "mode": r.image_settings.color_mode,
        "samples": getattr(scene.eevee, "taa_render_samples", 64)})


def _world(scene, s):
    w = bpy.data.worlds.get(WORLD) or bpy.data.worlds.new(WORLD)
    try:
        w.use_nodes = True                 # removed in Blender 6: worlds always have nodes then
    except (AttributeError, TypeError):
        pass
    nt = w.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputWorld")
    amb = nt.nodes.new("ShaderNodeBackground")            # what lights the subject: neutral, never the backdrop
    amb.inputs["Color"].default_value = (0.55, 0.55, 0.58, 1.0)
    amb.inputs["Strength"].default_value = 0.9
    amb.location = (-400, 150)
    if s.backdrop == "TRANSPARENT":
        nt.links.new(amb.outputs[0], out.inputs["Surface"])
        return w
    bg = nt.nodes.new("ShaderNodeBackground")             # what the camera sees
    bg.inputs["Strength"].default_value = 1.0
    bg.location = (-400, -150)
    if s.backdrop == "COLOR":
        bg.inputs["Color"].default_value = (*s.color_a, 1.0)
    else:
        win = nt.nodes.new("ShaderNodeTexCoord")
        win.location = (-1300, -250)
        dist = nt.nodes.new("ShaderNodeVectorMath")
        dist.operation = "DISTANCE"
        dist.inputs[1].default_value = (0.5, 0.5, 0.0)
        dist.location = (-1100, -250)
        rng = nt.nodes.new("ShaderNodeMapRange")
        rng.inputs["From Min"].default_value, rng.inputs["From Max"].default_value = 0.0, 0.75
        rng.clamp = True
        rng.location = (-900, -250)
        mix = nt.nodes.new("ShaderNodeMix")
        mix.data_type = "RGBA"
        mix.inputs[6].default_value = (*s.color_b, 1.0)    # A: centre
        mix.inputs[7].default_value = (*s.color_a, 1.0)    # B: edge
        mix.location = (-650, -250)
        nt.links.new(win.outputs["Window"], dist.inputs[0])
        nt.links.new(dist.outputs["Value"], rng.inputs["Value"])
        nt.links.new(rng.outputs["Result"], mix.inputs["Factor"])
        nt.links.new(mix.outputs[2], bg.inputs["Color"])
    lp = nt.nodes.new("ShaderNodeLightPath")
    lp.location = (-400, 350)
    mixs = nt.nodes.new("ShaderNodeMixShader")
    mixs.location = (-150, 0)
    nt.links.new(lp.outputs["Is Camera Ray"], mixs.inputs[0])
    nt.links.new(amb.outputs[0], mixs.inputs[1])
    nt.links.new(bg.outputs[0], mixs.inputs[2])
    nt.links.new(mixs.outputs[0], out.inputs["Surface"])
    return w


def _fit(scene, cam, centre, direction, pts, fill_x, fill_y):
    """Distance along `direction` at which every point is inside the central fill_x × fill_y of the frame."""
    quat = (-direction).to_track_quat("-Z", "Y")

    def inside(dist):
        cam.matrix_world = Matrix.LocRotScale(centre + direction * dist, quat, None)
        for p in pts:
            x, y, z = world_to_camera_view(scene, cam, p)
            if z <= 0 or abs(x - 0.5) * 2 > fill_x or abs(y - 0.5) * 2 > fill_y:
                return False
        return True

    _c, r = _sphere(pts)
    lo, hi = r * 0.2, r * 80
    for _ in range(36):
        mid = (lo + hi) / 2
        lo, hi = (lo, mid) if inside(mid) else (mid, hi)
    return hi


def _aim(az, el):
    a, e = math.radians(az), math.radians(el)
    return Vector((math.sin(a) * math.cos(e), -math.cos(a) * math.cos(e), math.sin(e))).normalized()


def build(context, quiet=False):
    """Create or refresh the studio around the subject. Returns (camera, subject objects) or None."""
    scene, s = context.scene, context.scene.ft_studio
    objs, _picked = subject_objects(context)
    if not objs:
        return None
    pts = _points(objs)
    if not pts:
        return None
    centre, r = _sphere(pts)
    _save_prev(scene)
    coll = _collection(scene)

    w, h = FORMATS[s.format]
    rd = scene.render
    rd.engine = _eevee()
    rd.resolution_x, rd.resolution_y, rd.resolution_percentage = w, h, 100
    rd.film_transparent = s.backdrop == "TRANSPARENT"
    rd.image_settings.file_format = "PNG"
    rd.image_settings.color_mode = "RGBA" if rd.film_transparent else "RGB"
    scene.view_settings.view_transform = "Standard"
    try:
        scene.eevee.taa_render_samples = s.samples
    except AttributeError:
        pass
    scene.world = _world(scene, s)

    cdata = bpy.data.cameras.get(CAM) or bpy.data.cameras.new(CAM)
    cdata.sensor_width, cdata.lens = 36.0, s.lens
    cdata.shift_x = cdata.shift_y = 0.0
    cam = _object(coll, CAM, cdata)
    fp = bpy.data.objects.get("FP_Camera") if s.camera == "FIRST_PERSON" else None
    if fp is not None and fp.type == "CAMERA":
        scene.camera = fp                              # the game's own view: keep its position and field of view
        pos = fp.matrix_world.translation.copy()
    else:
        scene.camera = cam
        az, el = ANGLES[s.angle]
        direction = _aim(az, el)
        off = 0.0 if s.side == "CENTER" else 0.4      # how far the subject moves from the middle (-1..1 across the frame)
        fill_x = min(s.fill, 1.0 - off - 0.01)         # sideways it must still fit after the shift
        dist = _fit(scene, cam, centre, direction, pts, fill_x, s.fill)
        cdata.clip_start, cdata.clip_end = dist * 0.01, dist * 100
        pos = centre + direction * dist
        quat = (-direction).to_track_quat("-Z", "Y")
        cam.matrix_world = Matrix.LocRotScale(pos, quat, None)
        if off:                                        # camera shift moves the picture the other way
            k = off / 2 * (1.0 if w >= h else w / h)
            cdata.shift_x = -k if s.side == "RIGHT" else k

    fwd = (centre - pos).normalized()
    right = fwd.cross(Vector((0, 0, 1)))
    right = right.normalized() if right.length > 1e-6 else Vector((1, 0, 0))
    up = right.cross(fwd).normalized()
    towards = -fwd
    spots = {"key": (-2.0, 2.2, 2.4, 2.4), "fill": (3.0, 0.5, 1.6, 3.0),
             "rim_a": (1.6, 1.8, -3.0, 2.0), "rim_b": (-2.4, 1.0, -3.0, 2.0)}
    mood = MOODS[s.mood]
    for name, (rx, ux, tx, size) in spots.items():
        color, strength = mood[name]
        data = bpy.data.lights.get(f"FT_Studio_{name}") or bpy.data.lights.new(f"FT_Studio_{name}", "AREA")
        data.color, data.energy, data.size = color, POWER[name] * strength * r * r, size * r
        ob = _object(coll, f"FT_Studio_{name}", data)
        ob.location = centre + (right * rx + up * ux + towards * tx) * r
        ob.rotation_euler = (centre - ob.location).to_track_quat("-Z", "Y").to_euler()
    return cam, objs


def remove(context):
    scene = context.scene
    _restore()
    for ob in [o for o in bpy.data.objects if o.get("ft_studio")]:
        bpy.data.objects.remove(ob)
    coll = bpy.data.collections.get(COLL)
    if coll is not None:
        bpy.data.collections.remove(coll)
    for kind, names in ((bpy.data.cameras, (CAM,)), (bpy.data.lights, [l.name for l in bpy.data.lights
                                                                       if l.name.startswith("FT_Studio_")])):
        for n in names:
            if kind.get(n):
                kind.remove(kind[n])
    raw = scene.get("ft_studio_prev")
    if raw:
        p = json.loads(raw)
        r = scene.render
        r.engine, r.resolution_x, r.resolution_y, r.resolution_percentage = p["engine"], p["x"], p["y"], p["pct"]
        r.film_transparent = p["transparent"]
        r.image_settings.file_format, r.image_settings.color_mode = p["fmt"], p["mode"]
        scene.view_settings.view_transform = p["transform"]
        try:
            scene.eevee.taa_render_samples = p["samples"]
        except AttributeError:
            pass
        scene.world = bpy.data.worlds.get(p["world"]) if p["world"] else None
        scene.camera = bpy.data.objects.get(p["camera"]) if p["camera"] else None
        del scene["ft_studio_prev"]
    w = bpy.data.worlds.get(WORLD)
    if w is not None:
        bpy.data.worlds.remove(w)


_RENDERABLE = {"MESH", "CURVE", "SURFACE", "META", "FONT", "VOLUME", "CURVES", "POINTCLOUD", "LIGHT", "GREASEPENCIL"}
_hidden = []


def _restore(*_):
    """Show again what isolate hid (also called by Blender when a render ends or is cancelled)."""
    for name in _hidden:
        ob = bpy.data.objects.get(name)
        if ob is not None:
            ob.hide_render = False
    _hidden.clear()
    for handlers in (bpy.app.handlers.render_complete, bpy.app.handlers.render_cancel):
        if _restore in handlers:
            handlers.remove(_restore)


def _isolate(scene, subject):
    keep = set(subject)
    for ob in scene.objects:
        if ob in keep or ob.get("ft_studio") or ob.type not in _RENDERABLE or ob.hide_render:
            continue
        ob.hide_render = True
        _hidden.append(ob.name)
    for handlers in (bpy.app.handlers.render_complete, bpy.app.handlers.render_cancel):
        if _restore not in handlers:
            handlers.append(_restore)


def output_folder(context):
    s = context.scene.ft_studio
    if s.folder:
        return bpy.path.abspath(s.folder)
    if bpy.data.filepath:
        return os.path.join(os.path.dirname(bpy.data.filepath), "thumbnails")
    pics = os.path.join(os.path.expanduser("~"), "Pictures")
    return os.path.join(pics if os.path.isdir(pics) else tempfile.gettempdir(), "Finals thumbnails")


def next_path(folder, base):
    base = "".join(c for c in base if c not in '<>:"/\\|?*').strip() or "thumbnail"
    n = 1
    while os.path.exists(os.path.join(folder, f"{base}_{n:03d}.png")):
        n += 1
    return os.path.join(folder, f"{base}_{n:03d}")


# ── operators ──

class FT_OT_studio_build(bpy.types.Operator):
    """Set up (or refresh) the studio camera, lights and backdrop around the selected items"""
    bl_idname = "finals_texturer.studio_build"
    bl_label = "Build / Update Studio"

    def execute(self, context):
        if build(context) is None:
            self.report({"WARNING"}, "Nothing to shoot yet: import an item or select the objects you want")
            return {"CANCELLED"}
        return {"FINISHED"}


class FT_OT_studio_remove(bpy.types.Operator):
    """Delete the studio and put the render settings back the way they were"""
    bl_idname = "finals_texturer.studio_remove"
    bl_label = "Remove Studio"

    def execute(self, context):
        remove(context)
        return {"FINISHED"}


class FT_OT_studio_render(bpy.types.Operator):
    """Render the picture and save it as a PNG (builds the studio first)"""
    bl_idname = "finals_texturer.studio_render"
    bl_label = "Render Thumbnail"

    def execute(self, context):
        built = build(context)
        if built is None:
            self.report({"WARNING"}, "Nothing to shoot yet: import an item or select the objects you want")
            return {"CANCELLED"}
        folder = output_folder(context)
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError as e:
            self.report({"ERROR"}, f"Can't write to {folder}: {e}")
            return {"CANCELLED"}
        base = next_path(folder, context.scene.ft_studio.filename)
        context.scene.render.filepath = base
        self.report({"INFO"}, f"Rendering to {base}.png")
        _restore()
        if context.scene.ft_studio.isolate:
            _isolate(context.scene, built[1])
        try:
            bpy.ops.render.render("EXEC_DEFAULT" if bpy.app.background else "INVOKE_DEFAULT", write_still=True)
        except RuntimeError as e:
            _restore()
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        if bpy.app.background:
            _restore()
        return {"FINISHED"}


class FT_OT_studio_open(bpy.types.Operator):
    """Open the folder the renders go to"""
    bl_idname = "finals_texturer.studio_open"
    bl_label = "Open Folder"

    def execute(self, context):
        folder = output_folder(context)
        os.makedirs(folder, exist_ok=True)
        bpy.ops.wm.path_open(filepath=folder)
        return {"FINISHED"}


CLASSES = (FT_StudioProps, FT_OT_studio_build, FT_OT_studio_remove, FT_OT_studio_render, FT_OT_studio_open)


# ── panel ──

def draw_pose(layout, context):
    """The Posing tab's controls (and First Person, when this build has it) inside the Studio."""
    s = context.scene.ft_studio
    box = layout.box()
    box.prop(s, "show_pose", icon="TRIA_DOWN" if s.show_pose else "TRIA_RIGHT", emboss=False)
    if not s.show_pose:
        return
    try:
        from . import poses_tab
    except ImportError:                                # the stand-alone Studio has no posing
        box.label(text="Posing needs the full Finals Texturer add-on", icon="INFO")
        return
    if hasattr(context.scene, "ft_pose_mode"):         # this build has First Person
        from . import first_person
        box.row().prop(context.scene, "ft_pose_mode", expand=True)
        if context.scene.ft_pose_mode == "FIRST_PERSON":
            first_person.draw(box, context)
            return
    poses_tab.draw(box, context)


def draw(layout, context):
    s = context.scene.ft_studio
    draw_pose(layout, context)
    objs, picked = subject_objects(context)
    row = layout.row()
    if objs:
        row.label(text=f"Subject: {len(objs)} {'selected' if picked else 'visible'} object(s)", icon="OUTLINER_OB_MESH")
    else:
        row.label(text="Import an item or select what to shoot", icon="INFO")
    col = layout.column(align=True)
    if bpy.data.objects.get("FP_Camera") is not None:
        col.prop(s, "camera", text="")
    col.prop(s, "format", text="")
    col.prop(s, "backdrop", text="")
    if s.backdrop != "TRANSPARENT":
        row = col.row(align=True)
        row.prop(s, "color_a", text="Edge" if s.backdrop == "GRADIENT" else "Colour")
        if s.backdrop == "GRADIENT":
            row.prop(s, "color_b", text="Centre")
    col = layout.column(align=True)
    col.prop(s, "mood")
    col.prop(s, "angle")
    col.row(align=True).prop(s, "side", expand=True)
    col = layout.column(align=True)
    col.prop(s, "fill", slider=True)
    col.prop(s, "lens")
    col = layout.column(align=True)
    col.prop(s, "isolate")
    col.prop(s, "samples")
    row = layout.row(align=True)
    row.operator(FT_OT_studio_build.bl_idname, icon="CAMERA_DATA")
    row.operator(FT_OT_studio_remove.bl_idname, text="", icon="X")
    big = layout.row()
    big.scale_y = 1.6
    big.operator(FT_OT_studio_render.bl_idname, icon="RENDER_STILL")
    col = layout.column(align=True)
    col.prop(s, "folder", text="")
    row = col.row(align=True)
    row.prop(s, "filename", text="")
    row.operator(FT_OT_studio_open.bl_idname, text="", icon="FILE_FOLDER")
    layout.label(text="Saved to: " + output_folder(context), icon="FILE_IMAGE")


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    bpy.types.Scene.ft_studio = PointerProperty(type=FT_StudioProps)


def unregister():
    del bpy.types.Scene.ft_studio
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
