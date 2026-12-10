"""Build Blender materials from resolved UE material parameters.

One builder per master shader type (see defaults.shader_type):
* common.py    Ctx and shared helpers, generic fallback
* clothing.py  clothing shaders
* character.py body, face, eyes, hair, glitter…
* weapon.py    weapon skins (M_Weapon_Base_5Layers)
* screen.py    gadget screens and sight glass
"""

from .. import defaults
from .common import Ctx, build_generic
from .clothing import (build_attachment, build_feather, build_glass, build_hologram, build_lace,
                       build_lace_skirt, build_layered, build_plastic_sheet, build_preview, build_team_color,
                       build_watch)
from .character import (build_eye, build_eyelash, build_face, build_glitter, build_hair_cards, build_hidden,
                        build_nails, build_skin, build_teeth)
from .weapon import build_weapon, build_weapon_fx, build_weapon_preset, build_weapon_text
from .weapon_rank import build_weapon_crystal, build_weapon_fresnel
from .weapon_progression import build_weapon_progression
from .weapon_lavalamp import build_lava_lamp
from .weapon_ice import build_ice
from .screen import build_lens_glass, build_multi_screen, build_weapon_screen
from .objects import (build_atk_4materials, build_atk_button, build_atk_canister, build_cashout_prop,
                      build_character_totem, build_decal_branding, build_object_glass, build_progress_light,
                      build_props01, build_props_cloth, build_flag, build_vegetation,
                      build_tree_trunk, build_trims, build_spline_cable, build_decal_pom_masked,
                      build_2layer_blend, build_decal_grunge, build_arena_sack, build_hologram_wireframe)

BUILDERS = {
    defaults.LAYERED: lambda ctx: build_layered(ctx, old_gen=False),
    defaults.LAYERED_OLD: lambda ctx: build_layered(ctx, old_gen=True),
    defaults.PREVIEW: build_preview,
    defaults.LACE: build_lace,
    defaults.LACE_SKIRT: build_lace_skirt,
    defaults.FEATHER: build_feather,
    defaults.ATTACHMENT: build_attachment,
    defaults.GLASS: build_glass,
    defaults.HOLOGRAM: build_hologram,
    defaults.PLASTIC_SHEET: build_plastic_sheet,
    defaults.TEAM_COLOR: build_team_color,
    defaults.SKIN: build_skin,
    defaults.FACE: build_face,
    defaults.EYE: build_eye,
    defaults.EYELASH: build_eyelash,
    defaults.TEETH: build_teeth,
    defaults.HIDDEN: build_hidden,
    defaults.WEAPON: build_weapon,
    defaults.WEAPON_PRESET: build_weapon_preset,
    defaults.WEAPON_TEXT: build_weapon_text,
    defaults.WEAPON_FX: build_weapon_fx,
    defaults.WEAPON_SCREEN: build_weapon_screen,
    defaults.MULTI_SCREEN: build_multi_screen,
    defaults.LENS_GLASS: build_lens_glass,
    defaults.HAIR: build_hair_cards,
    defaults.NAILS: build_nails,
    defaults.WATCH: build_watch,
    defaults.GLITTER: build_glitter,
    defaults.WEAPON_FRESNEL: build_weapon_fresnel,
    defaults.WEAPON_CRYSTAL: build_weapon_crystal,
    defaults.WEAPON_PROGRESSION: build_weapon_progression,
    defaults.WEAPON_LAVALAMP: build_lava_lamp,
    defaults.WEAPON_ICE: build_ice,
    defaults.OBJ_CANISTER: build_atk_canister,
    defaults.OBJ_CASHOUT: build_cashout_prop,
    defaults.OBJ_PROGRESS: build_progress_light,
    defaults.OBJ_TOTEM: build_character_totem,
    defaults.OBJ_GLASS: build_object_glass,
    defaults.OBJ_ATK: build_atk_4materials,
    defaults.OBJ_DECAL: build_decal_branding,
    defaults.OBJ_BUTTON: build_atk_button,
    defaults.OBJ_PROPS: build_props01,
    defaults.OBJ_CLOTH: build_props_cloth,
    defaults.OBJ_FLAG: build_flag,
    defaults.OBJ_VEG: build_vegetation,
    defaults.OBJ_TRUNK: build_tree_trunk,
    defaults.OBJ_TRIMS: build_trims,
    defaults.OBJ_CABLE: build_spline_cable,
    defaults.OBJ_POM_DECAL: build_decal_pom_masked,
    defaults.OBJ_2LAYER: build_2layer_blend,
    defaults.OBJ_GRUNGE: build_decal_grunge,
    defaults.OBJ_ARENA_SACK: build_arena_sack,
    defaults.OBJ_HOLOGRAM: build_hologram_wireframe,
    defaults.GENERIC: build_generic,
}


def build_material(mat, params, finder, log, detail_uv=None, cm_per_unit=1.0, uv_maps=()):
    kind = defaults.shader_type(params)
    if mat.node_tree is None:
        mat.use_nodes = True
    ctx = Ctx(mat, params, finder, log, detail_uv=detail_uv, cm_per_unit=cm_per_unit, uv_maps=uv_maps)
    BUILDERS[kind](ctx)
    mat["ft_material"] = params.name
    mat["ft_chain"] = " > ".join(params.chain)
    mat["ft_shader"] = kind
    return kind
