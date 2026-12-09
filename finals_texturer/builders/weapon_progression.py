"""M_WeaponProgression (the SkyVoid skins and other weapon progression skins), from the game's compiled
base-pass shader (dev_tools/shader_extract, 2026-11-30).

* Base: sat(lerp(BaseColorA, BaseColorB, NWO A) + (curvature - 0.5) x BaseCurvatureColorWeight).
* Swirl: PatternTexture sampled twice on UV2 x UVScale (UV1 when UseUV1 is 0), pushed along the tangent-space
  view vector by 0.025 x PatternHeight and by half that (fake depth). w = frac(time x CycleSpeed + u x
  UVX_CycleOffset + second sample), turned into a sharp triangle pulse ^4, lifted by PatternBrightnessOffset;
  pattern = lerp(PatternColorA, PatternColorB, w x first sample), shown inside PatternIDMask.
* Two solid materials on top (Second..., then First...): Color x (1 + 2 x CurvatureWeight x (curvature - 0.5)),
  with their own metalness and roughness, inside their ID masks.
* Detail slice darkens colour and scales roughness as on the layered weapon shader; no edge wear, no dirt.
  Base metalness / roughness lerp by NWO A; clear coat from ClearCoatOpacity / Roughness.

The game scrolls and cycles the swirl over time: the "Pattern time (s)" value node holds that time (0 = the
store picture's moment). Mirrored UV islands push the fake depth the same way as the others.
"""

from .common import _col, _packed_normal

# the master's own defaults, for parameters no instance sets
SCALARS = {
    "DetailTiling": 6.0, "DetailType": 0.0, "DetailNormalStrength": 1.0, "DetailRoughnessStrength": 0.5,
    "BaseCurvatureColorWeight": 1.0, "BaseCurvatureRoughnessWeight": 1.0, "BaseMetalnessA": 0.0,
    "BaseMetalnessB": 1.0, "BaseRoughnessA": 0.1, "BaseRoughnessB": 1.0, "UseUV1": 1.0, "UVScale": 1.0,
    "PanningX": 0.0, "PanningY": 0.0, "PatternHeight": -10.0, "CycleSpeed": 0.5, "UVX_CycleOffset": 0.1,
    "PatternBrightnessOffset": 1.0, "PatternUseBlackMask": 0.0, "PatternInvertMask": 0.0,
    "SecondMaterialCurvatureWeight": 0.5, "SecondMaterialUseBlackMask": 0.0, "SecondMaterialnvertMask": 0.0,
    "SecondMaterialMetallic": 1.0, "SecondMaterialRoughness": 0.2,
    "FirstMaterialCurvatureWeight": 0.5, "FirstMaterialUseBlackMask": 0.0, "FirstMaterialInvertMask": 0.0,
    "FirstMaterialMetallic": 1.0, "FirstMaterialRoughness": 0.2,
    "ClearCoatOpacity": 0.5, "ClearCoatRoughness": 1.0,
}
VECTORS = {
    "BaseColorA": (0.04, 0.04, 0.04, 1.0), "BaseColorB": (0.04, 0.04, 0.04, 1.0),
    "PatternColorA": (0.04, 0.04, 0.04, 1.0), "PatternColorB": (0.8, 0.8, 0.8, 1.0),
    "PatternIDMask": (1.0, 0.0, 0.0, 0.0), "SecondMaterialIDMask": (0.0, 0.0, 0.0, 1.0),
    "SecondMaterialColor": (0.070537, 0.085142, 0.09375, 1.0),
    "FirstMaterialIDMask": (0.0, 1.0, 0.0, 0.0), "FirstMaterialColor": (0.723055, 0.38643, 0.168269, 1.0),
}


def _mask(ctx, ids, name, empty_of_all, saturate=True):
    """dot(ID, <name>IDMask), + the empty ID area (UseBlackMask), optionally inverted."""
    p, nb = ctx.p, ctx.nb
    key = name + "IDMask"
    w = tuple(p.v(key, VECTORS[key])) + (0.0,) * 4
    m = nb.vmath("DOT_PRODUCT", ids.outputs["Color"], (w[0], w[1], w[2]), label=f"{name or 'Base'} mask")
    if w[3]:
        m = nb.math("MULTIPLY_ADD", ids.outputs["Alpha"], w[3], m)
    black_name = name + "UseBlackMask"
    black = p.s(black_name, SCALARS[black_name])
    if black:
        if empty_of_all:
            r, g, b = nb.separate(ids.outputs["Color"])
            total = nb.add(nb.add(r, g), nb.add(b, ids.outputs["Alpha"]), clamp=True)
        else:                                   # the shader tests the picked mask itself here
            total = nb.math("MULTIPLY", m, 4.0, clamp=True)
        m = nb.math("MULTIPLY_ADD", nb.math("ROUND", nb.sub(1.0, total)), black, m)
    inv_name = "SecondMaterialnvertMask" if name == "SecondMaterial" else name + "InvertMask"
    inv = p.s(inv_name, SCALARS[inv_name])
    if inv:
        m = nb.math("MULTIPLY_ADD", nb.math("MULTIPLY_ADD", m, -2.0, 1.0), inv, m)
    return nb.math("ADD", m, 0.0, clamp=True) if saturate else m


def _swirl(ctx, s):
    """0..1 mix between PatternColorA and B, or None without the pattern texture."""
    from .weapon import _tex_ok
    p, nb = ctx.p, ctx.nb
    path = _tex_ok(p, "PatternTexture")
    if not path or not ctx.finder.find_texture(path):
        if path:
            ctx._warn_missing(path.split("/")[-1].split(".")[0], path)
        return None
    u, v, _z = nb.separate(ctx.uv(detail=s("UseUV1") > 0.0))
    # the game's UV runs downwards: work there, flip back for Blender
    gv = nb.sub(1.0, v)
    time = ctx.param_value("Pattern time (s)", 0.0)
    scale = s("UVScale")
    pu = nb.math("MULTIPLY_ADD", time, s("PanningX"), nb.mul(u, scale))
    pv = nb.math("MULTIPLY_ADD", time, s("PanningY"), nb.mul(gv, scale))

    # tangent-space view vector (x along +u, y along the picture's up)
    geo = nb.node("ShaderNodeNewGeometry")
    tan = nb.node("ShaderNodeTangent", "Tangent (UV 1)")
    tan.direction_type = "UV_MAP"
    if ctx.uv_maps:
        tan.uv_map = ctx.uv_maps[0]
    view = geo.outputs["Incoming"]
    vx = nb.vmath("DOT_PRODUCT", tan.outputs["Tangent"], view, label="View along tangent")
    up = nb.vmath("CROSS_PRODUCT", geo.outputs["Normal"], tan.outputs["Tangent"])
    vy = nb.vmath("DOT_PRODUCT", up, view, label="View along bitangent")

    tex = []
    for depth, label in ((1.0, "Swirl (near)"), (0.5, "Swirl (far)")):
        h = 0.025 * depth * s("PatternHeight")
        su = nb.math("MULTIPLY_ADD", vx, h, pu)
        sv = nb.math("MULTIPLY_ADD", vy, -h, pv)          # downwards = against the picture's up
        vec = nb.combine(su, nb.sub(1.0, sv), 0.0, label=f"{label} UV")
        n = ctx.tex(path, data=True, vector=vec, label=label, follow_srgb=True)
        tex.append(ctx.red(n))

    phase = nb.math("MULTIPLY_ADD", u, s("UVX_CycleOffset"), nb.mul(time, s("CycleSpeed")))
    w = nb.math("FRACT", nb.add(phase, tex[1]))
    w = nb.sub(1.0, nb.mul(nb.math("ABSOLUTE", nb.sub(w, 0.5)), 2.0))
    w = nb.math("POWER", nb.math("MAXIMUM", w, 0.0), 4.0, label="Pulse")
    off = s("PatternBrightnessOffset")
    w = nb.mul(nb.add(w, off), 1.0 / (off + 1.0))
    return nb.mul(w, tex[0])


def build_weapon_progression(ctx):
    """See the module docstring."""
    from .weapon import DTN, _tex_ok
    p, nb = ctx.p, ctx.nb
    s = lambda n: p.s(n, SCALARS[n])
    col = lambda n: _col(p.v(n, VECTORS[n]))
    bsdf = ctx.bsdf()

    ctx.section("Textures")
    def tex(name, **kw):
        path = _tex_ok(p, name)
        return ctx.tex(path, **kw) if path else None
    nwo = tex("NWO", data=True, packed=True, label="NWO (normal RG, variation A)")
    ids = tex("Masks", data=True, packed=True, label="ID masks")
    curv_n = tex("Curvature", data=True, label="Curvature")
    var = nwo.outputs["Alpha"] if nwo is not None else 0.5
    curv = nb.sub(ctx.red(curv_n), 0.5) if curv_n is not None else 0.0        # signed, 0 = flat

    ctx.section("Base")
    color = nb.mix(ctx.param_color("BaseColorA", col("BaseColorA")), ctx.param_color("BaseColorB", col("BaseColorB")),
                   var, label="BaseColorA / B")
    k = s("BaseCurvatureColorWeight")
    if k and curv_n is not None:
        off = nb.mul(curv, k)
        color = nb.mix(color, nb.combine(off, off, off), 1.0, "ADD", clamp_result=True, label="Curvature colour")
    metal = nb.lerp(s("BaseMetalnessA"), s("BaseMetalnessB"), var)
    rough = nb.lerp(s("BaseRoughnessA"), s("BaseRoughnessB"), var)
    if curv_n is not None:
        rough = nb.math("MULTIPLY_ADD", curv, -s("BaseCurvatureRoughnessWeight"), rough, clamp=True)

    ctx.section("Swirl")
    swirl = _swirl(ctx, s)
    if swirl is not None:
        pattern = nb.mix(ctx.param_color("PatternColorA", col("PatternColorA")),
                         ctx.param_color("PatternColorB", col("PatternColorB")), swirl, label="PatternColorA / B")
        m = _mask(ctx, ids, "Pattern", True, saturate=False) if ids is not None else 1.0
        color = nb.mix(color, pattern, m, label="Swirl inside its mask")

    if ids is not None:
        for name in ("SecondMaterial", "FirstMaterial"):
            ctx.section(name)
            m = _mask(ctx, ids, name, False)
            shade = nb.math("MULTIPLY_ADD", curv, 2.0 * s(name + "CurvatureWeight"), 1.0)
            solid = nb.vmath("SCALE", ctx.param_color(name + "Color", col(name + "Color")), scale=shade,
                             label=f"{name} colour")
            color = nb.mix(color, solid, m, label=name)
            metal = nb.lerp(metal, s(name + "Metallic"), m)
            rough = nb.lerp(rough, s(name + "Roughness"), m)

    ctx.section("Detail & normals")
    dtn = ctx.slice(DTN, s("DetailType"), data=True, packed=True, scale=s("DetailTiling") or 1.0,
                    label="Detail (normal RG, A)")
    if dtn is not None:
        d = dtn.outputs["Alpha"]
        color = nb.vmath("SCALE", color, scale=nb.math("MULTIPLY_ADD", d, -0.6, 1.3), label="Detail colour")
        rs = s("DetailRoughnessStrength")
        rough = nb.math("MULTIPLY", rough, nb.math("MULTIPLY_ADD", d, 2.0 * rs, 1.0 - rs), clamp=True)
    if nwo is not None:
        st = s("DetailNormalStrength")
        if dtn is not None and st:
            from .. import groups
            nr, ng, _nb = nb.separate(nwo.outputs["Color"])
            dr, dg, _db = nb.separate(dtn.outputs["Color"])
            rg = nb.group(groups.normal_from_rg(), label="Normal from RG (+ detail)")
            nb.feed(rg.inputs["X"], nb.mul(nr, nb.math("MULTIPLY_ADD", dr, 2.0 * st, 1.0 - st)))
            nb.feed(rg.inputs["Y"], nb.mul(ng, nb.math("MULTIPLY_ADD", dg, 2.0 * st, 1.0 - st)))
            nb.feed(rg.inputs["Strength"], 1.0)
            nb.feed(bsdf.inputs["Normal"], ctx.normal_map(rg.outputs[0]))
        else:
            nb.feed(bsdf.inputs["Normal"], _packed_normal(ctx, nwo)[0])

    nb.feed(bsdf.inputs["Base Color"], color)
    nb.feed(bsdf.inputs["Metallic"], nb.math("ADD", metal, 0.0, clamp=True))
    nb.feed(bsdf.inputs["Roughness"], rough)
    nb.feed(bsdf.inputs["Coat Weight"], s("ClearCoatOpacity"))
    nb.feed(bsdf.inputs["Coat Roughness"], max(0.0, min(1.0, s("ClearCoatRoughness"))))
    ctx.finish(two_sided=bool(p.two_sided))
