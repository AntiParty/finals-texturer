"""Gadget screens and sight glass (H+ Infuser, Healing Beam, Multi-Device).

The master shaders are compiled, so their fixed colours are matched to the game by eye (H+ Infuser,
2026-11-27): near-black glass, a pale blue-white outline around the symbol, an orange bleed and
horizontal scanlines. What the material instances do set (symbol colour, icon, size, position) is read.
"""

import math

from .common import _alpha_range, _col

# linear colours
SCREEN_BLACK = (0.003, 0.0018, 0.0009, 1.0)
OUTLINE = (0.61, 0.75, 0.83, 1.0)
SCANLINES = 60            # over the height of the screen
GLASS = (0.40, 0.55, 0.66, 1.0)


def _screen_bsdf(ctx, glow):
    """Dark, glossy screen glass that emits `glow`."""
    nb = ctx.nb
    bsdf = ctx.bsdf()
    nb.feed(bsdf.inputs["Base Color"], SCREEN_BLACK)
    nb.feed(bsdf.inputs["Roughness"], 0.12)
    nb.feed(bsdf.inputs["Emission Color"], glow)
    nb.feed(bsdf.inputs["Emission Strength"], 1.0)
    ctx.finish(two_sided=True)


def build_weapon_screen(ctx):
    """M_WeaponScreen_Healing. ScreenTexture is a mask: R = symbol, G = its outline, B = glow around it."""
    p, nb = ctx.p, ctx.nb
    color = p.v("OverheatColor" if p.s("IsOverheated", 0.0) > 0.5 else "OverheatProgressColor", (40, 16.8, 10, 1))
    peak = max(color[0], color[1], color[2], 1e-6)
    hue = [c / peak for c in color[:3]]
    fill = tuple(0.5 * h + 0.5 for h in hue) + (1.0,)       # the bright symbol washes towards white in game
    bleed = tuple(0.3 * h for h in hue) + (1.0,)
    tex = ctx.tex(p.t("ScreenTexture"), data=True, packed=True, label="ScreenTexture (R symbol, G outline, B glow)",
                  extension="CLIP")
    if tex is None:
        return _screen_bsdf(ctx, SCREEN_BLACK)
    r, g, b = nb.separate(tex.outputs["Color"])
    outside = nb.sub(1.0, g)
    glow = nb.mix(SCREEN_BLACK, bleed, nb.mul(b, outside, clamp=True), label="Glow around the symbol")
    glow = nb.mix(glow, fill, nb.mul(r, outside, clamp=True), label="Symbol")
    glow = nb.mix(glow, OUTLINE, g, label="Outline")
    v = nb.separate(ctx.uv())[1]
    wave = nb.math("SINE", nb.mul(v, 2.0 * math.pi * SCANLINES))
    lines = nb.map_range(wave, -0.3, 0.3, 0.72, 1.0)
    _screen_bsdf(ctx, nb.mix((0, 0, 0, 1), glow, lines, label="Scanlines"))


def build_multi_screen(ctx):
    """M_MultiDeviceScreen_01: one icon (IconTexture, else the logo mask) on a dark screen."""
    p, nb = ctx.p, ctx.nb
    path = p.t("IconTexture") or p.t("MultiDeviceMask")
    scale = p.s("Icon_Scale", 1.0) or 1.0
    shift = (0.5 - p.s("Icon_Pos_X", 0.0), 0.5 - p.s("Icon_Pos_Y", 0.0), 0.0)
    # the screen's UVs are turned a quarter: U runs down the screen, V across it
    u, v, _w = nb.separate(ctx.uv())
    upright = nb.combine(v, nb.sub(1.0, u), 0.0)
    uv = nb.vmath("ADD", nb.vmath("SCALE", nb.vmath("SUBTRACT", upright, (0.5, 0.5, 0.0)), scale=1.0 / scale),
                  shift, label="Icon size / position")
    tex = ctx.tex(path, data=True, packed=True, vector=uv, label="Icon", extension="CLIP")
    if tex is None:
        return _screen_bsdf(ctx, SCREEN_BLACK)
    # UI icons are cut out by alpha; the logo mask is white on black with a solid alpha
    alpha = _alpha_range(tex.image)
    cover = tex.outputs["Alpha"] if alpha and 0.0 < alpha[1] and alpha[0] < 0.99 else ctx.red(tex)
    strength = p.s("EmissiveStrength", 1.0)
    color = [c * strength for c in p.v("EmissiveColor", (0.53, 0.53, 0.55, 1))[:3]]
    _screen_bsdf(ctx, nb.mix(SCREEN_BLACK, _col(color), cover, label="Icon on the screen"))


def build_lens_glass(ctx):
    """M_LensGlass_Translucent (sight windows): ColorInner at the centre to ColorOuter at the frame, each with
    its own opacity (A). Weapon sights are nearly clear and darken at the rim; the H+ Infuser's tint is bright,
    which the game shows as a pale blue wash over the whole window."""
    p, nb = ctx.p, ctx.nb
    inner = p.v("ColorInner", (0, 0, 0, 0))
    outer = p.v("ColorOuter", (0, 0, 0, 0.5))
    wash = min(1.0, 1.2 * max(outer[:3]))          # ~0 for the dark weapon sights, 0.35 for the H+ Infuser
    bsdf = ctx.bsdf()
    u, v, _w = nb.separate(nb.vmath("SUBTRACT", ctx.uv(), (0.5, 0.5, 0.0)))
    edge = nb.math("MAXIMUM", nb.math("ABSOLUTE", u), nb.math("ABSOLUTE", v))
    edge = nb.map_range(edge, 0.25, 0.5, 0.0, 1.0)
    nb.feed(bsdf.inputs["Base Color"], nb.mix(_col(inner), _col(outer), edge, label="Centre to rim tint"))
    nb.feed(bsdf.inputs["Roughness"], 0.05)
    nb.feed(bsdf.inputs["Specular IOR Level"], 0.15)        # a glare would hide what is behind the glass
    nb.feed(bsdf.inputs["Alpha"], nb.map_range(edge, 0.0, 1.0, min(1.0, inner[3] + wash), min(1.0, outer[3] + wash)))
    nb.feed(bsdf.inputs["Emission Color"], GLASS)
    nb.feed(bsdf.inputs["Emission Strength"], wash)
    ctx.finish(two_sided=True, blended=True)
