"""M_LegendaryWeapon_Ice_01 (the "Glacial Yield" skins: AKM, BFR Titan, M11), read from the game's compiled
shader (dev_tools/shader_extract, 2026-12-10). Subsurface shading, masked (the mask only cuts the spawn effect).

Two UV sets: UV1 is the weapon's own (NWO normal, curvature, dirt), UV2 carries the ice. The ice textures are
sampled at UV2 transposed (v, u) x TilingNormalTiling:
    IceMasks (T_Weapon_Ice_CA): R = crack colour mask, B = solid ice (0 = surface crack); G / A are the same
        masks once the ice has broken (after ShotsBeforeFirstBreak shots: left out, the builder shows it whole)
    NormalTiling (T_Weapon_Ice_N): RG = ice normal, A = roughness
Normal = overlay(NWO RG, (NormalTiling RG - 0.5) x NormalTilingStrength + 0.5).
A second IceMasks sample, through a plane inside the part (PlanePosition / PlaneUp / PlaneForward / PlaneSize x
PlaneTiling, fading with depth), gives the internal cracks: R2, B2, depth fade z.
    crack  = sat((1 - B) + z (1 - B2))
    inner  = lerp(R2 x InternalCracksBrightness, R2 x InternalPieceBrightness x z, z B2) + InternalOffset
    t      = sat((UV2 v + UV1PosX) x UV1TilingX)                    (along the gun)
    colour = lerp(lerp(ColorStartB, ColorEndB, t), lerp(ColorStartA, ColorEndA, t), V . (detail normal tilt)) x inner
    colour = lerp(R x SurfaceCrackColorMultiply, colour, B)
    dirt d = DirtTexture R (UV1 x DirtTiling) x DirtStrength; frost f = sat(sat((curv + FrostCurvatureOffest) x
        ForstCurvatureMultiplier) - DirtTexture R x FrostDirtBlend) x FrostMaskBlend
    base   = sat(lerp(lerp(colour, DirtColour, d) + (curv - 0.5) x BaseCurvatureColorWeight, UpFacingColor,
             f x FrostColorBlend))
    metal  = sat(lerp(Metallic (1 - d), UpFacingMetallic, f)); roughness NormalTiling A -> CracksRoughness (crack)
             -> DirtRoughness (d) -> UpFacingRoughness (f)
    fres   = max((1 - sat(N.V))^2, 0.15)^2
    glow   = (colour / 4 + crack x CrackEmissiveMultiplier x fres + EmissiveAmbientColor
             + EmissiveFresnelColor x EmissiveFresnelIntensity x fres (1 - z (1 - B2))^2) x EmissiveMultiplier x 0.05 x k
    subsurface: colour x SubsurfaceTint x (1 - crack), amount lerp(PieceSubsurface .. CrackSubsurface by crack^2, 1, f)

Approximations: the internal plane is not ray-traced, the second sample uses the object position projected onto
the plane (z fixed at 0.5); the animated Voronoi shimmer (ShimmerIntensity is 0.007 on these skins), the
break-by-shots and the fire light-up when shooting are left out. k (an engine exposure constant in game) is 6 here,
matched by eye to the skins' store icons.
"""
from .common import _col
from .weapon_rank import _tex

DEFAULTS = {  # the master's own values, for anything the instances leave out
    "TilingNormalTiling": 1.0, "NormalTilingStrength": 1.0, "PlaneSize": 1.0, "PlaneTiling": 1.0,
    "InternalCracksBrightness": 1.0, "InternalPieceBrightness": 0.25, "InternalOffset": 0.0,
    "UseVerticalUV1": 0.0, "UV1PosX": 0.0, "UV1TilingX": 1.0, "EmissiveFresnelIntensity": 2.0,
    "EmissiveMultiplier": 3.0, "BaseCurvatureColorWeight": 1.0, "DirtTiling": 1.0, "DirtStrength": 0.64,
    "ForstCurvatureMultiplier": 4.0, "FrostCurvatureOffest": -0.4, "FrostDirtBlend": 0.2, "FrostMaskBlend": 1.0,
    "FrostColorBlend": 1.0, "Metallic": 0.0, "UpFacingMetallic": 0.0, "CracksRoughness": 0.8,
    "DirtRoughness": 0.5, "UpFacingRoughness": 0.95, "PieceSubsurface": 0.2, "CrackSubsurface": 0.9,
}
COLORS = {
    "PlanePosition": (0.0, 0.0, 0.0), "PlaneUp": (1.0, 0.184, 0.0), "PlaneForward": (0.2, 0.3, 1.0),
    "CrackEmissiveMultiplier": (0.0, 0.528, 1.0), "EmissiveAmbientColor": (0.086, 0.227, 0.352),
    "EmissiveFresnelColor": (0.407, 0.597, 0.781), "SurfaceCrackColorMultiply": (0.728, 0.813, 0.896),
    "ColorStartA": (0.871, 0.338, 0.0), "ColorEndA": (0.871, 0.121, 0.051),
    "ColorStartB": (0.871, 0.153, 0.0), "ColorEndB": (0.871, 0.073, 0.081),
    "DirtColour": (0.087, 0.076, 0.07), "UpFacingColor": (0.651, 0.836, 0.953),
    "SubsurfaceTint": (0.168, 0.208, 0.229),
}


def _norm(v):
    n = sum(x * x for x in v) ** 0.5 or 1.0
    return tuple(x / n for x in v)


def build_ice(ctx):
    p, nb = ctx.p, ctx.nb
    s = lambda name: p.s(name, DEFAULTS[name])
    col = lambda name: tuple(p.v(name, COLORS[name] + (1.0,))[:3])

    ctx.section("Ice UV")
    uv2 = ctx.uv_channel(1) or ctx.uv()
    u, v, _z = nb.separate(uv2)
    tl = s("TilingNormalTiling")
    # the shader samples UV2 as stored (v, u): transposed
    ice_uv = nb.combine(nb.mul(nb.sub(1.0, v), tl), nb.sub(1.0, nb.mul(u, tl)), 0.0, label="Ice UV (transposed)")

    ctx.section("Ice masks")
    masks = _tex(ctx, "IceMasks", data=True, packed=True, vector=ice_uv, label="IceMasks")
    if masks is not None:
        mr, _mg, mb = nb.separate(masks.outputs["Color"], label="Ice masks")
    else:
        mr, mb = 0.0, 1.0
    # internal layer: the same masks on a plane through the part (object position projected onto it)
    up, fwd = _norm(col("PlaneUp")), _norm(col("PlaneForward"))
    side = (up[2] * fwd[1] - up[1] * fwd[2], up[0] * fwd[2] - up[2] * fwd[0], up[1] * fwd[0] - up[0] * fwd[1])
    pos = nb.vmath("SUBTRACT", nb.node("ShaderNodeTexCoord").outputs["Object"], col("PlanePosition"))
    k = s("PlaneTiling") * 0.5 / max(s("PlaneSize"), 1e-4)
    pu = nb.math("MULTIPLY_ADD", nb.vmath("DOT_PRODUCT", pos, side), k, 0.5)
    pv = nb.math("MULTIPLY_ADD", nb.vmath("DOT_PRODUCT", pos, fwd), k, 0.5)
    inner_uv = nb.combine(pu, nb.sub(1.0, pv), 0.0, label="Internal plane UV")
    inner = _tex(ctx, "IceMasks", data=True, packed=True, vector=inner_uv, label="IceMasks (inside)")
    if inner is not None:
        r2, _g2, b2 = nb.separate(inner.outputs["Color"], label="Internal masks")
    else:
        r2, b2 = 0.0, 1.0
    z = 0.5
    crack = nb.math("MULTIPLY_ADD", nb.sub(1.0, b2), z, nb.sub(1.0, mb), clamp=True, label="Crack")

    ctx.section("Normal")
    nwo = _tex(ctx, "Normal", data=True, packed=True, label="Normal (NWO)")
    tiling = _tex(ctx, "NormalTiling", data=True, packed=True, vector=ice_uv, label="NormalTiling")
    normal = None
    if nwo is not None:
        base_n = nwo.outputs["Color"]
        if tiling is not None:
            ts = s("NormalTilingStrength")
            tn = nb.mix((0.5, 0.5, 0.5, 1.0), tiling.outputs["Color"], ts, label="Ice normal strength") \
                if ts != 1.0 else tiling.outputs["Color"]
            base_n = nb.mix(base_n, tn, 1.0, "OVERLAY", label="Overlay ice normal")
        nr, ng, _nb = nb.separate(base_n)
        normal = ctx.normal_map(nb.combine(nr, ng, 1.0))
    rough0 = tiling.outputs["Alpha"] if tiling is not None else 0.5

    ctx.section("Ice colour")
    inside = nb.lerp(nb.mul(r2, s("InternalCracksBrightness")), nb.mul(r2, s("InternalPieceBrightness") * z),
                     nb.mul(b2, z))
    inside = nb.add(inside, s("InternalOffset"))
    gv = u if s("UseVerticalUV1") >= 0.5 else nb.sub(1.0, v)
    t = nb.math("MULTIPLY", nb.add(gv, s("UV1PosX")), s("UV1TilingX"), clamp=True, label="Along the gun")
    col_b = nb.mix(_col(col("ColorStartB")), _col(col("ColorEndB")), t, label="Colour B")
    col_a = nb.mix(_col(col("ColorStartA")), _col(col("ColorEndA")), t, label="Colour A")
    geo = nb.node("ShaderNodeNewGeometry")
    if normal is not None:
        tilt = nb.vmath("DOT_PRODUCT", geo.outputs["Incoming"],
                        nb.vmath("SUBTRACT", normal, geo.outputs["Normal"]), label="Detail tilt to view")
        colour = nb.mix(col_b, col_a, nb.math("ADD", tilt, 0.0, clamp=True), label="B to A by tilt")
    else:
        colour = col_b
    colour = nb.vmath("SCALE", colour, scale=inside)
    surf = nb.vmath("SCALE", _col(col("SurfaceCrackColorMultiply")), scale=mr)
    colour = nb.mix(surf, colour, mb, clamp_result=True, label="Surface cracks")

    ctx.section("Dirt and frost")
    curv_t = _tex(ctx, "Curvature", data=True, label="Curvature")
    curv = ctx.red(curv_t) if curv_t is not None else 0.5
    dirt_t = _tex(ctx, "DirtTexture", data=True, scale=s("DirtTiling"), label="Dirt")
    dirt_r = ctx.red(dirt_t) if dirt_t is not None else 0.0
    d = nb.mul(dirt_r, s("DirtStrength"))
    base = nb.mix(colour, _col(col("DirtColour")), d, label="Dirt")
    off = nb.mul(nb.sub(curv, 0.5), s("BaseCurvatureColorWeight"))
    base = nb.mix(base, nb.combine(off, off, off), 1.0, "ADD", label="Curvature colour")
    f = nb.math("MULTIPLY", nb.add(curv, s("FrostCurvatureOffest")), s("ForstCurvatureMultiplier"), clamp=True)
    f = nb.math("MULTIPLY_ADD", dirt_r, -s("FrostDirtBlend"), f, clamp=True)
    f = nb.mul(f, s("FrostMaskBlend"))
    base = nb.mix(base, _col(col("UpFacingColor")), nb.mul(f, s("FrostColorBlend")), clamp_result=True,
                  label="Frost")

    ctx.section("Surface")
    bsdf = ctx.bsdf()
    nb.feed(bsdf.inputs["Base Color"], base)
    metal = nb.math("MULTIPLY", nb.sub(1.0, d), s("Metallic"))
    nb.feed(bsdf.inputs["Metallic"], nb.math("ADD", nb.lerp(metal, s("UpFacingMetallic"), f), 0.0, clamp=True))
    rough = nb.lerp(rough0, s("CracksRoughness"), crack)
    rough = nb.lerp(rough, s("DirtRoughness"), d, clamp=True)
    nb.feed(bsdf.inputs["Roughness"], nb.lerp(rough, s("UpFacingRoughness"), f, clamp=True))
    if normal is not None:
        nb.feed(bsdf.inputs["Normal"], normal)
    sss = nb.math("MULTIPLY_ADD", nb.mul(crack, crack), s("CrackSubsurface") - s("PieceSubsurface"),
                  s("PieceSubsurface"))
    nb.feed(bsdf.inputs["Subsurface Weight"], nb.lerp(sss, 1.0, f, clamp=True))
    tint = col("SubsurfaceTint")
    peak = max(tint) or 1.0
    nb.feed(bsdf.inputs["Subsurface Radius"], tuple(c / peak for c in tint))
    nb.feed(bsdf.inputs["Subsurface Scale"], 0.01)

    ctx.section("Glow")
    nv = nb.math("ADD", nb.vmath("DOT_PRODUCT", normal if normal is not None else geo.outputs["Normal"],
                                 geo.outputs["Incoming"]), 0.0, clamp=True)
    fres = nb.math("MAXIMUM", nb.math("POWER", nb.sub(1.0, nv), 2.0), 0.15)
    fres = nb.math("MULTIPLY", fres, fres, label="Fresnel")
    glow = nb.vmath("SCALE", colour, scale=0.25)
    glow = nb.vmath("ADD", glow, nb.vmath("SCALE", _col(col("CrackEmissiveMultiplier")), scale=nb.mul(crack, fres)))
    glow = nb.vmath("ADD", glow, _col(col("EmissiveAmbientColor")))
    clear = nb.math("MULTIPLY_ADD", nb.sub(1.0, b2), -z, 1.0)
    rim = nb.mul(nb.mul(fres, nb.mul(clear, clear)), s("EmissiveFresnelIntensity"))
    glow = nb.vmath("ADD", glow, nb.vmath("SCALE", _col(col("EmissiveFresnelColor")), scale=rim), label="Ice glow")
    nb.feed(bsdf.inputs["Emission Color"], glow)
    nb.feed(bsdf.inputs["Emission Strength"], s("EmissiveMultiplier") * 0.3)
    ctx.finish(two_sided=True)
