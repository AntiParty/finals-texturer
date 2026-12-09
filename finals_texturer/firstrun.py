"""First-time setup: what is still missing before imports work, with a one-click fix where there is one.

- The FModel export folder is filled in from FModel's own settings when none is set.
- The PSK mesh importer is switched on, or installed from extensions.blender.org, with one button.
- Textures every face and weapon shares (Export Now doesn't reach them through an item) are offered once.
- A "Finish setup" box at the top of the panel lists only what is still missing.
"""

import os
import textwrap

import addon_utils
import bpy

from . import exporter

PSK_ID = "io_scene_psk_psa"
FMODEL_URL = "https://fmodel.app/"

# (shared folder, one file that shows it has been exported)
SHARED = (
    ("Discovery/Content/Discovery/Characters/Heads/Shared", "Textures/T_Face_NeckFade.png"),
    ("Discovery/Content/Discovery/Items/Shared", "Textures/Details/Weapon_DTN_LAYER4.png"),
)


def psk_ready():
    # bpy.ops looks operators up lazily, so ask for the operator's type
    try:
        bpy.ops.psk.import_file.get_rna_type()
    except Exception:
        return False
    return True


def _psk_module():
    """Module name of an installed (maybe disabled) PSK importer, or ''."""
    return next((m.__name__ for m in addon_utils.modules() if m.__name__.rsplit(".", 1)[-1] == PSK_ID), "")


def fill_export_folder(prefs):
    """Use FModel's export folder when the user hasn't set one. Returns the folder it set, or ''."""
    if prefs is None or prefs.export_root or not exporter.bundled():
        return ""
    folder = exporter.check().get("fmodel_exports") or ""
    if not folder:
        return ""
    try:
        # a new FModel user has exported nothing yet: Export Now fills this in
        os.makedirs(os.path.join(folder, "Discovery", "Content"), exist_ok=True)
    except OSError:
        return ""
    prefs.export_root = folder
    bpy.context.preferences.is_dirty = True
    return folder


def missing_shared(root):
    """Shared folders still to export into this Exports folder."""
    if not root or not os.path.isdir(root):
        return []
    return [folder for folder, probe in SHARED
            if not os.path.isfile(os.path.join(root, *folder.split("/"), *probe.split("/")))]


class FT_OT_install_psk(bpy.types.Operator):
    """Switch on the free PSK mesh importer, downloading it from extensions.blender.org first if needed"""
    bl_idname = "finals_texturer.install_psk"
    bl_label = "Install Mesh Importer"

    def _fail(self, message):
        self.report({"ERROR"}, message)
        return {"CANCELLED"}

    def execute(self, context):
        by_hand = "Install 'Unreal PSK/PSA' from Preferences > Get Extensions"
        if not psk_ready() and not _psk_module():
            if not bpy.app.online_access:
                return self._fail("Turn on Preferences > System > Network > Allow Online Access, then try again")
            repo = next((r for r in context.preferences.extensions.repos
                         if r.module == "blender_org" and r.enabled), None)
            if repo is None:
                return self._fail("The extensions.blender.org repository is switched off. " + by_hand)
            try:
                bpy.ops.extensions.repo_sync(repo_directory=repo.directory)
                bpy.ops.extensions.package_install(repo_directory=repo.directory, pkg_id=PSK_ID,
                                                   enable_on_install=True)
            except RuntimeError as e:
                return self._fail(f"Download failed ({str(e).strip()}). {by_hand}")
        module = _psk_module()
        if not psk_ready() and module:
            addon_utils.enable(module, default_set=True, persistent=True)
        if not psk_ready():
            return self._fail("The mesh importer didn't start. " + by_hand)
        context.preferences.is_dirty = True
        self.report({"INFO"}, "Mesh importer ready")
        return {"FINISHED"}


def missing(root=""):
    """What is still to do, as [(kind, text)]: "psk", "fmodel" and/or "shared"."""
    out = []
    if not psk_ready():
        out.append(("psk", "Blender needs a mesh importer (free)."))
    if exporter.bundled():
        state = exporter.check()
        if not state.get("ok"):
            out.append(("fmodel", " ".join(state.get("problems", [])) or "FModel isn't set up yet."))
        elif missing_shared(root):
            out.append(("shared", "Textures shared by all faces and weapons: up to 160 MB, once."))
    return out


def draw(layout, root):
    todo = missing(root)
    if not todo:
        return
    box = layout.box()
    box.label(text="Finish setup", icon="INFO")
    for kind, text in todo:
        col = box.column(align=True)
        for line in textwrap.wrap(text, 32):
            col.label(text=line)
        if kind == "psk":
            col.operator(FT_OT_install_psk.bl_idname, icon="IMPORT")
        elif kind == "shared":
            exporter.draw(col, missing_shared(root), "shared textures", label="Get Shared Textures")
        else:
            row = col.row(align=True)
            row.operator("wm.url_open", text="Get FModel", icon="URL").url = FMODEL_URL
            row.operator("finals_texturer.check_setup", text="Check Again", icon="FILE_REFRESH")


def register(prefs_getter):
    bpy.utils.register_class(FT_OT_install_psk)

    def later():                      # preferences can't be written while the add-on is registering
        fill_export_folder(prefs_getter())
        return None

    bpy.app.timers.register(later, first_interval=0.5)


def unregister():
    bpy.utils.unregister_class(FT_OT_install_psk)
