"""M_LegendaryWeapon_LavaLamp (the "Glo-Wave" Minigun skin and other lava lamp weapon skins), read from the game's
compiled shader (the same shader as the lava lamp charm's, dev_tools/shader_extract, 2026-12-02).

The part is a chrome glass tube (Metallic / Roughness, base colour 0.2 rising to 0.9 at grazing angles, flat normal)
whose inside glows. In game the glow is ray-marched: three wax bubbles of radius Bubble_Radius in a tube of radius
Plane_Radius, in a space where the height runs BottomHeight .. TopHeight along ForwardAxis. Their heights move on
t = game time x 0.2 + Bubble_Time_Offset:
    h0 = lo + (span - 0.05) (0.5 + 0.5 sin t) + 0.025,   h1 with cos (0.937 t),   h2 with sin (1.137 t)
    lo = BottomHeight - 0.01, span = TopHeight - BottomHeight + 0.02
and join smoothly (polynomial smooth-min, k = Bubble_Radius). Where a ray hits wax the colour is
    light = Back -> Middle -> Front by height (sat(2 h), sat(2 h - 1)), dark the same with the Dark colours,
    lerp(light, dark, 4 x DepthScale x depth) + the end lights (Top / Bottom LightColor) x rim^4,
and nothing where it misses.

Approximation: Cycles can't ray-march, so each pixel samples the slice of that field at its sideways offset from the
tube's axis (a sphere's thickness there is sqrt(R^2 - d^2)); the cap plates and their light stripes aren't built.
The end plates melt bubbles in as the game does. The animation is the "Lamp time" value (driven by the frame, game speed); change "Lamp speed" to run it faster.
"""
from .common import _col

DEFAULTS = {"BottomHeight": 0.448, "TopHeight": 1.0, "Bubble_Radius": 0.05, "Plane_Radius": 0.1,
            "DepthScale": 1.0, "Bubble_Time_Offset": 0.0, "Metallic": 1.0, "Roughness": 0.2}
COLORS = {"TopLightColor": (6.0, 1.0, 1.0), "BottomLightColor": (6.0, 5.0, 1.7),
          "BubblesColorBackLight": (0.0, 0.3, 1.0), "BubblesColorBackDark": (0.0, 0.15, 0.36),
          "BubblesColorMiddleLight": (1.0, 0.32, 0.29), "BubblesColorMiddleDark": (0.12, 0.07, 0.19),
          "BubblesColorFrontLight": (1.0, 0.0, 0.04), "BubblesColorFrontDark": (0.15, 0.0, 0.0)}


def _drive_time(ctx, node_name):
    """A Value node that follows the frame, in seconds."""
    n = ctx.nb.node("ShaderNodeValue", "Lamp time (s)")
    n.name = node_name
    fc = ctx.mat.node_tree.driver_add(f'nodes["{node_name}"].outputs[0].default_value')
    fc.driver.type = "SCRIPTED"
    fc.driver.expression = "frame / 24"
    return n.outputs[0]


def build_lava_lamp(ctx):
    """See the module docstring."""
    p, nb = ctx.p, ctx.nb
    s = lambda name: p.s(name, DEFAULTS[name])
    col = lambda name: tuple(p.v(name, COLORS[name] + (1.0,))[:3]) + (1.0,)
    axis = tuple(p.v("ForwardAxis", (1.0, 0.0, 0.0, 1.0))[:3])
    bottom, top = s("BottomHeight"), s("TopHeight")
    radius, plane = max(s("Bubble_Radius"), 1e-3), max(s("Plane_Radius"), 1e-3)
    depth_scale = s("DepthScale")
    lo, span = bottom - 0.01, top - bottom + 0.02

    ctx.section("Lamp space")
    tc = nb.node("ShaderNodeTexCoord", "Bounding box (0..1)")
    gen = tc.outputs["Generated"]
    hn = nb.vmath("DOT_PRODUCT", gen, axis, label="Height along the tube (0..1)")
    centred = nb.vmath("SCALE", nb.vmath("SUBTRACT", gen, (0.5, 0.5, 0.5)), scale=2.0)
    across = nb.vmath("MULTIPLY", centred, tuple(1.0 - a for a in axis), label="Offset from the axis")
    geo = nb.node("ShaderNodeNewGeometry")
    vt = nb.node("ShaderNodeVectorTransform", "View direction (object space)", vector_type="VECTOR",
                 convert_from="WORLD", convert_to="OBJECT")
    nb.feed(vt.inputs["Vector"], geo.outputs["Incoming"])
    side = nb.vmath("NORMALIZE", nb.vmath("CROSS_PRODUCT", axis, vt.outputs[0]))
    sn = nb.vmath("DOT_PRODUCT", across, side, label="Sideways across the tube (-1..1)")
    sl = nb.mul(sn, plane)                                         # the same, in lamp units
    zc = nb.math("SQRT", nb.math("MAXIMUM", nb.sub(plane * plane, nb.mul(sl, sl)), 0.0), label="Glass to axis")
    hl = nb.math("MULTIPLY_ADD", hn, top - bottom, bottom, label="Lamp height")

    ctx.section("Bubbles")
    clock = _drive_time(ctx, "LampTime")
    speed = ctx.param_value("Lamp speed", 1.0)
    t = nb.math("MULTIPLY_ADD", nb.mul(clock, speed), 0.2, s("Bubble_Time_Offset"), label="Bubble time")
    sdfs = []
    for fn, rate in (("SINE", 1.0), ("COSINE", 0.937), ("SINE", 1.137)):
        wave = nb.math(fn, nb.mul(t, rate))
        h = nb.math("MULTIPLY_ADD", nb.math("MULTIPLY_ADD", wave, 0.5, 0.5), span - 0.05, lo + 0.025)
        dh = nb.sub(hl, h)
        d = nb.math("SQRT", nb.add(nb.mul(dh, dh), nb.mul(sl, sl)))
        sdfs.append(nb.sub(d, radius))

    def smin(a, b, k=radius):
        hh = nb.clamp01(nb.math("MULTIPLY_ADD", nb.sub(b, a), 0.5 / k, 0.5))
        return nb.sub(nb.lerp(b, a, hh), nb.mul(nb.mul(hh, nb.sub(1.0, hh)), k))

    field = smin(smin(sdfs[0], sdfs[1]), sdfs[2])
    # the two end plates: bubbles that come close melt into them (smooth-min with k = 2 x radius)
    caps = nb.sub(span, nb.mul(nb.math("ABSOLUTE", nb.sub(hl, (bottom + top) / 2.0)), 2.0), clamp=False)
    field = smin(field, caps, 2.0 * radius)
    wax = nb.map_range(field, 0.01, -0.01, 0.0, 1.0, mode="SMOOTHSTEP", label="Wax")
    d_eff = nb.math("MAXIMUM", nb.add(field, radius), 0.0)
    zhalf = nb.math("SQRT", nb.math("MAXIMUM", nb.sub(radius * radius, nb.mul(d_eff, d_eff)), 0.0))
    depth = nb.math("MAXIMUM", nb.sub(zc, zhalf), 0.0, label="Depth into the glass")

    ctx.section("Colour")
    f1 = nb.map_range(hn, 0.0, 0.5, label="Back to middle")
    f2 = nb.map_range(hn, 0.5, 1.0, label="Middle to front")

    def ramp3(back, mid, front, label):
        return nb.mix(nb.mix(_col(col(back)), _col(col(mid)), f1), _col(col(front)), f2, label=label)

    light = ramp3("BubblesColorBackLight", "BubblesColorMiddleLight", "BubblesColorFrontLight", "Light by height")
    dark = ramp3("BubblesColorBackDark", "BubblesColorMiddleDark", "BubblesColorFrontDark", "Dark by height")
    deep = nb.clamp01(nb.mul(depth, 4.0 * depth_scale))
    bubble = nb.mix(light, dark, deep, label="Light to dark with depth")
    # the lamp's end lights catch the bubbles' edges
    edge = nb.math("POWER", nb.sub(1.0, nb.clamp01(nb.mul(zhalf, 1.0 / radius))), 4.0, label="Rim")
    ends = nb.mix(_col(col("BottomLightColor")), _col(col("TopLightColor")), hn, label="End lights")
    rim = nb.vmath("SCALE", ends, scale=nb.mul(edge, nb.sub(1.0, nb.clamp01(nb.mul(depth, depth_scale)))))
    glow = nb.vmath("SCALE", nb.vmath("ADD", bubble, rim), scale=wax)

    ctx.section("Glass")
    bsdf = ctx.bsdf()
    nd = nb.vmath("DOT_PRODUCT", geo.outputs["Normal"], geo.outputs["Incoming"])
    grazing = nb.sub(1.0, nb.math("ABSOLUTE", nd))
    sheen = nb.math("MINIMUM", nb.math("POWER", nb.add(grazing, 0.2), 4.0), 1.0)
    base = nb.math("MULTIPLY_ADD", sheen, 0.7, 0.2, label="Base grey (0.2 .. 0.9)")
    nb.feed(bsdf.inputs["Base Color"], nb.combine(base, base, base))
    nb.feed(bsdf.inputs["Metallic"], s("Metallic"))
    nb.feed(bsdf.inputs["Roughness"], s("Roughness"))
    nb.feed(bsdf.inputs["Emission Color"], glow)
    nb.feed(bsdf.inputs["Emission Strength"], 1.0)
    ctx.finish(two_sided=bool(p.two_sided))
