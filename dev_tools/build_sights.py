"""Build finals_texturer/data/sights.json: every weapon's sights (name, tags, parts) from the game files.

    python dev_tools/build_sights.py [path to finals_anim_export.exe] [scratch folder]

Each weapon has one WeaponAttachmentDataAsset per sight under Items/Firearms/<category>/<weapon>/Attachments/
Sight_<Type>/DA_Sight_<Type>_<Weapon>, next to a DA_UIMetaData_ file with the sight's name. A sight's Parts are the
meshes it adds (a static mesh from Items/Firearms/Shared/Sights or Mounts, the socket on the weapon, a local offset,
rotation and scale) and its Tags decide which of the weapon's own parts appear (the iron sights need the IronSights
tag, a mount needs NeedsMount, a riser NeedsRiser...). Only metadata is stored: no game files.

The same file also carries, per weapon, how its first-person view is set when aiming ("view"): the viewmodel field of
view (DA_ItemAnimation: FirstPersonMeshesFov / FirstPersonMeshesZoomFov) and the game's per-sight offsets
(DA_WeaponProperties: ItemAttachmentAnimationCustomizationData). Each override is keyed by a sight tag and holds
additive offsets for the viewmodel in view space (X forward, Y right, Z up, cm): WeaponLocationOffset always, and
WeaponLocationZoomOffset while aiming. They are what lines each sight up with the screen centre.

The sight meshes carry a "Sight_Reticle" socket (where the reticle sits, in the mesh's space): it is stored per mesh
under "reticles" so First Person can put it on the centre of the screen when aiming.

Each sight also names the post-process material that draws its reticle while aiming (M_PP_Scope: a reticle texture,
colour, scale and opacity); those are stored per sight under "reticle" so a build can offer the game's own look.

Needs FModel set up for THE FINALS (the reader uses its settings). The reader is found through FT_READER or the
first argument.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "finals_texturer", "data", "sights.json")
ITEMS = "Discovery/Content/Discovery/Items/"
SIGHT_DA = re.compile(r"^(Discovery/Content/Discovery/Items/(Firearms/[^/]+/[^/]+))/Attachments/(Sight_[^/]+)/(DA_Sight_[^/]+)\.uasset$")


def run(reader, args):
    r = subprocess.run([reader] + args, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        sys.exit(f"reader failed: {' '.join(args[:3])}\n{r.stdout[-1500:]}\n{r.stderr[-1500:]}")
    return r.stdout


def ref(o):
    return (o or {}).get("ObjectPath") if isinstance(o, dict) else None


def main():
    reader = (sys.argv[1] if len(sys.argv) > 1 else os.environ.get("FT_READER", ""))
    if not os.path.isfile(reader):
        sys.exit("Pass the path of finals_anim_export.exe (or set FT_READER)")
    scratch = sys.argv[2] if len(sys.argv) > 2 else tempfile.mkdtemp(prefix="ft_sights_")
    listing = run(reader, ["search", "Attachments/Sight_", ".uasset"]).splitlines()
    das = [l.strip().replace("\\", "/") for l in listing if SIGHT_DA.match(l.strip().replace("\\", "/"))]
    pkgs = [d[:-len(".uasset")] for d in das]
    metas = [re.sub(r"/DA_Sight_", "/DA_UIMetaData_Sight_", p) for p in pkgs]
    todo = pkgs + metas
    for i in range(0, len(todo), 40):
        run(reader, ["json", scratch] + todo[i:i + 40])
    # per-weapon view data
    wdirs = sorted({SIGHT_DA.match(p + ".uasset").group(1) for p in pkgs})
    vlist = run(reader, ["search", "DA_", ".uasset"]).splitlines()
    vfiles = [l.strip().replace("\\", "/")[:-len(".uasset")] for l in vlist
              if re.match(r"^(" + "|".join(re.escape(d) for d in wdirs) + r")/DA_(ItemAnimation|WeaponProperties)_[^/]+\.uasset$",
                          l.strip().replace("\\", "/"))]
    for i in range(0, len(vfiles), 40):
        run(reader, ["json", scratch] + vfiles[i:i + 40])
    view = {}
    for pkg in vfiles:
        f = os.path.join(scratch, *pkg.split("/")) + ".json"
        if not os.path.isfile(f):
            continue
        wid = re.match(r"^Discovery/Content/Discovery/Items/(Firearms/[^/]+/[^/]+)/", pkg).group(1)
        v = view.setdefault(wid, {"fov": None, "zoom_fov": None, "overrides": {}})
        for e in json.load(open(f, encoding="utf-8")):
            pr = e.get("Properties") or {}
            if e.get("Type") == "ItemAnimationDataAsset":
                info = pr.get("AnimatedItemInfo") or {}
                v["fov"], v["zoom_fov"] = info.get("FirstPersonMeshesFov"), info.get("FirstPersonMeshesZoomFov")
            if e.get("Type") == "ItemAttachmentAnimationCustomizationData":
                for o in pr.get("AnimationOverrides") or []:
                    tag = (o.get("Key") or {}).get("TagName")
                    ws = (o.get("Value") or {}).get("WeaponOffsetSettings") or {}
                    if not tag:
                        continue
                    vec = lambda k: [round(float((ws.get(k) or {}).get(a, 0.0)), 4) for a in "XYZ"]
                    rot = lambda k: [round(float((ws.get(k) or {}).get(a, 0.0)), 4) for a in ("Pitch", "Yaw", "Roll")]                         if isinstance(ws.get(k), dict) and "Pitch" in ws.get(k) else vec(k)
                    v["overrides"][tag] = {"loc": vec("WeaponLocationOffset"), "loc_zoom": vec("WeaponLocationZoomOffset"),
                                           "rot": rot("WeaponRotationOffset"), "rot_zoom": rot("WeaponRotationZoomOffset")}
    # reticle sockets of the sight meshes
    out, missing = {}, 0
    for pkg in pkgs:
        m = SIGHT_DA.match(pkg + ".uasset")
        wdir, wid, folder, name = m.group(1), m.group(2), m.group(3), m.group(4)
        f = os.path.join(scratch, *pkg.split("/")) + ".json"
        if not os.path.isfile(f):
            missing += 1
            continue
        exp = next((e for e in json.load(open(f, encoding="utf-8")) if e.get("Type") == "WeaponAttachmentDataAsset"), None)
        if exp is None:
            continue
        pr = exp.get("Properties") or {}
        parts = []
        for p in pr.get("Parts") or []:
            skeletal = bool(p.get("bUseSkeletalMesh"))
            mesh = ref(p.get("SkeletalMesh") if skeletal else p.get("Mesh")) or ref(p.get("Mesh"))
            parts.append({"mesh": mesh or "", "socket": p.get("AttachmentSocket") or "",
                          "offset": p.get("LocalOffset") or {}, "rotation": p.get("LocalRotation") or {},
                          "scale": p.get("LocalScale") or {}, "req": p.get("RequiredTags") or [],
                          "repl": p.get("ReplacesPartUsingTags") or []})
        title = folder[len("Sight_"):]
        mf = os.path.join(scratch, *(wdir + "/Attachments/" + folder + "/" + name.replace("DA_Sight_", "DA_UIMetaData_Sight_")).split("/")) + ".json"
        pretty = ""
        if os.path.isfile(mf):
            for e in json.load(open(mf, encoding="utf-8")):
                if e.get("Type") == "WeaponAttachmentMetaDataItem":
                    pretty = ((e.get("Properties") or {}).get("PrettyName") or {}).get("SourceString") or ""
        out.setdefault(wid, []).append({
            "id": title, "name": pretty or title.replace("_", " "), "da": pkg, "tags": pr.get("Tags") or [], "zoom": (pr.get("ZoomingTag") or {}).get("TagName") or "",
            "pp": ref((next(iter(pr.get("PostProcessMaterialOverrides") or []), None) or {}).get("Material")) or "",
            "parts": parts})
    # the game's own reticle look per sight (the post-process material the sight DA names)
    pp_paths = {}
    for sl in out.values():
        for sg in sl:
            if sg.get("pp"):
                pp_paths[sg["pp"]] = None
    pp_pkgs = ["Discovery/Content/" + p.split(".")[0][len("/Game/"):] for p in pp_paths if p.startswith("/Game/")]
    for i in range(0, len(pp_pkgs), 40):
        run(reader, ["json", scratch] + pp_pkgs[i:i + 40])
    for path in list(pp_paths):
        f = os.path.join(scratch, *("Discovery/Content/" + path.split(".")[0][len("/Game/"):]).split("/")) + ".json"
        if not os.path.isfile(f):
            continue
        for e in json.load(open(f, encoding="utf-8")):
            pr = e.get("Properties") or {}
            if "MaterialInstance" not in e.get("Type", ""):
                continue
            tex = ""
            for t in pr.get("TextureParameterValues") or []:
                if t["ParameterInfo"]["Name"] == "ReticleTexture":
                    m = re.search(r"'([^']+)'", (t.get("ParameterValue") or {}).get("ObjectName", ""))
                    tex = m.group(1) if m else ""
            sc = {x["ParameterInfo"]["Name"]: x["ParameterValue"] for x in pr.get("ScalarParameterValues") or []}
            vec = {x["ParameterInfo"]["Name"]: x["ParameterValue"] for x in pr.get("VectorParameterValues") or []}
            col = vec.get("Reticle Color") or vec.get("InnerColor") or {"R": 1.0, "G": 0.0, "B": 0.0}
            top = max(1.0, col.get("R", 0), col.get("G", 0), col.get("B", 0))
            pp_paths[path] = {"texture": tex, "scale": sc.get("ReticleScale"), "opacity": sc.get("ReticleOpacity"),
                              "circle": bool(sc.get("MakeCircle")), "dot": sc.get("CenterDotSize"),
                              "color": [round(col.get(a, 0.0) / top, 3) for a in "RGB"]}
    for sl in out.values():
        for sg in sl:
            sg["reticle"] = pp_paths.get(sg.pop("pp", ""))
    reticles = {}
    mesh_paths = sorted({p["mesh"] for sl in out.values() for sg in sl for p in sg["parts"] if p["mesh"]})
    mesh_pkgs = []
    for mp in mesh_paths:
        pkg = mp.split(".")[0]
        if pkg.startswith("/Game/"):
            mesh_pkgs.append("Discovery/Content/" + pkg[len("/Game/"):])
    for i in range(0, len(mesh_pkgs), 40):
        run(reader, ["json", scratch] + mesh_pkgs[i:i + 40])
    for mp in mesh_paths:
        pkg = mp.split(".")[0]
        f = os.path.join(scratch, *("Discovery/Content/" + pkg[len("/Game/"):]).split("/")) + ".json"
        if not os.path.isfile(f):
            continue
        for e in json.load(open(f, encoding="utf-8")):
            pr = e.get("Properties") or {}
            if e.get("Type") == "StaticMeshSocket" and pr.get("SocketName") == "Sight_Reticle":
                rl = pr.get("RelativeLocation") or {}
                reticles[mp] = [round(float(rl.get(a, 0.0)), 4) for a in "XYZ"]
    for sights in out.values():
        sights.sort(key=lambda s: (s["id"].lower() != "ironsights_01", s["name"].lower(), s["id"].lower()))
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump({"version": 2, "generated": time.time(), "weapons": out, "view": view, "reticles": reticles}, fh, indent=0, ensure_ascii=False)
    print(f"{sum(len(v) for v in out.values())} sights on {len(out)} weapons, view data for {len(view)}, {len(reticles)} reticle sockets -> {os.path.normpath(OUT)}"
          + (f" ({missing} files missing)" if missing else ""))


if __name__ == "__main__":
    main()
