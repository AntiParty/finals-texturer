"""Esports / team bundle browser: a "Team" dropdown for the Weapons and Clothing tabs.

Picking a team lists everything of that team's bundle (jerseys, jackets, boots, gloves, masks, VFX, the outfit,
and the team weapon skins) in the tab's result list; clicking a row selects it like a search result.
Teams are found from the game's folder names: weapons 'Skins/Esport_01/Esport_01_<Team>', clothing
'…_Esport<Team>' / '<Team>Esport' / 'Outfits/Esport<Team>'. "Ranked League" groups the League Gold / Platinum /
Ruby / Emerald reward skins (weapons and clothing).
"""
import json
import os
import re

import bpy
from bpy.props import EnumProperty, StringProperty

ALL, LEAGUE, NONE = "~all", "~league", "NONE"
# lower-case letters/digits of the team token -> display name (aliases and the game's own typos included)
CANON = {"drg": "DRG", "fn": "FN ESPORTS", "fnesport": "FN ESPORTS", "fnesports": "FN ESPORTS",
         "kz": "KINGZERO", "kingzero": "KINGZERO", "kingzone": "KINGZERO",
         "geng": "GEN.G", "fivefears": "FIVE FEARS", "teamsecret": "TEAM SECRET", "ts": "TEAM SECRET",
         "apesquad": "APE SQUAD", "alliance": "ALLIANCE", "envy": "ENVY", "fnatic": "FNATIC", "kcp": "KCP",
         "ntmr": "NTMR", "pulsar": "PULSAR", "ssg": "SSG", "tsm": "TSM", "vanguard": "VANGUARD", "fyr": "FYR",
         "aimerz": "AIMERZ", "almerz": "AIMERZ", "elevate": "ELEVATE", "luminon": "LUMINON GAMING",
         "nfinite": "NFINITE", "nfnite": "NFINITE", "rad": "RAD", "takeflyte": "TAKE FLYTE",
         "moontheory": "MOON THEORY", "moontheroy": "MOON THEORY", "mthry": "MOON THEORY", "mthry26": "MOON THEORY",
         "pioneers": "PIONEERS"}
# team names that appear in paths without the word "Esport" (Moon Theory's boots, gloves, mask, tail, eyes, outfit)
_BARE = re.compile(r"MoonThe(?:o|)r(?:y|oy)|MTHRY", re.I)
_LEAGUE = re.compile(r"League(Gold|Platinum|Ruby|Emerald|Diamond|Bronze|Silver)|SeasonalLeague", re.I)
_cache = {}
_keep = []
_busy = {"on": False}
# Redrawing a panel is cheap only if nothing here is recomputed. Measured on the real library, one redraw with a team
# picked cost 115-185 ms (disk checks for every item of the bundle) and the Team dropdown 75 ms. These memos live
# until Rescan (which runs after every Export Now), like the add-on's other caches.
_tab_memo = {}
_bundle_memo = {}
_items_memo = {}


def clear_cache():
    for c in (_cache, _tab_memo, _bundle_memo, _items_memo):
        c.clear()


def _key(tok, strict):
    """Canonical key of a team token, or None (strict: only teams the table knows)."""
    tok = re.sub(r"(?i)esport(?:s(?![a-z]))?", "", tok)       # 'EsportSSG' -> 'SSG' (not 'SG')
    tok = re.sub(r"(?i)fighter$", "", tok)
    tok = re.sub(r"^20\d\d", "", tok)                          # 'Esport2026Elevate'
    tok = re.sub(r"(?:20)?2[56]$", "", tok)                     # 'Alliance26', 'ApeSquad2026'
    raw = re.sub(r"[^a-z0-9]", "", tok.lower())
    if not raw or raw.isdigit():
        return None
    if raw in CANON:
        return re.sub(r"[^a-z0-9]", "", CANON[raw].lower())
    return None if strict else raw


def team_of(text):
    """Team key (canonical lower-case) of a skin/outfit folder or path, LEAGUE for ranked rewards, or None."""
    t = text.replace("\\", "/").replace("CollegeSports", "")        # 'CollegeSports' contains 'esport'
    m = re.search(r"Esport_\d+_([A-Za-z0-9]+)(?=/)", t)           # weapons: Esport_01_<Team>
    if m:
        return _key(m.group(1), False)
    if _LEAGUE.search(t):
        return LEAGUE
    for seg in reversed(t.split("/")):
        if re.search("esport", seg, re.I):
            tok = seg.rsplit("_", 1)[-1]                        # Cotton_EsportAlliance -> EsportAlliance
            k = _key(tok, strict=True)
            if k:
                return k
            m = re.match(r"(?i)^[A-Za-z]+_esports?(?:20\d\d)?([A-Za-z]{2,})$", seg)
            if m:
                k = _key(m.group(1), False)
                if k:
                    return k
    m = _BARE.search(t)
    return re.sub(r"[^a-z0-9]", "", CANON["moontheory"].lower()) if m else None


_NAMES = {re.sub(r"[^a-z0-9]", "", v.lower()): v for v in CANON.values()}


def team_name(key):
    return "Ranked League" if key == LEAGUE else _NAMES.get(key, key.upper())


def _catalog(root, weapons, skins_of, cloth_entries):
    """{key: {"weap": [(wid, sid, skin name, weapon name)], "cloth": [(entry index, entry)]}}"""
    ck = (root, len(cloth_entries), id(cloth_entries))
    if ck in _cache:
        return _cache[ck]
    out = {}
    for w in weapons:
        for s in skins_of(w):
            if s["id"] == "DEFAULT":
                continue
            k = team_of(s["id"] + "/" + s.get("path", ""))
            if k:
                out.setdefault(k, {"weap": [], "cloth": []})["weap"].append((w["id"], s["id"], s["name"], w["name"]))
    for i, e in enumerate(cloth_entries):
        k = team_of(e.get("folder", ""))
        if k:
            out.setdefault(k, {"weap": [], "cloth": []})["cloth"].append((i, e))
    _cache.clear()
    _cache[ck] = out
    return out


def _tab_catalog(context, tab):
    from . import _root
    root = _root(context)
    hit = _tab_memo.get((tab, root))
    if hit is not None:
        return hit
    if tab == "weap":
        from . import weapons as W
        cat = _catalog(root, W.weapons(root), lambda w: W.skins(root, w), [])
    else:
        from . import clothing_tab
        cat = _catalog(root, [], lambda w: [], clothing_tab._lib_entries())
    if cat:                       # an empty answer may just mean the library isn't loaded yet: don't keep it
        _tab_memo[(tab, root)] = cat
    return cat


# ── extras: gadget skins, charms, sprays, stickers, player cards, club logos, emotes (data/team_extras.json) ──
KIND_LABEL = {"gadget": "Gadget skin", "charm": "Charm", "spray": "Spray", "sticker": "Weapon sticker",
              "playercard": "Player card", "logo": "Club logo", "emote": "Emote"}
KIND_ICON = {"gadget": "TOOL_SETTINGS", "charm": "KEYINGSET", "spray": "BRUSH_DATA", "sticker": "IMAGE_DATA",
             "playercard": "IMAGE_BACKGROUND", "logo": "COMMUNITY", "emote": "ARMATURE_DATA"}
_extra = {"items": None}


def extras():
    """[{team, kind, name, da, image, season}] shipped with the add-on."""
    if _extra["items"] is None:
        try:
            with open(os.path.join(os.path.dirname(__file__), "data", "team_extras.json"), encoding="utf-8") as fh:
                _extra["items"] = json.load(fh).get("items", [])
        except (OSError, ValueError):
            _extra["items"] = []
    return _extra["items"]


def extras_of(key):
    return [(i, x) for i, x in enumerate(extras()) if x["team"] == key]


def _season(text):
    m = re.search(r"20(2\d)", text)
    return f"20{m.group(1)}" if m else ""


def _label(name, season):
    return f"{name} ({season})" if season and season not in name else name


def _file(root, game_path, ext):
    return os.path.join(root, *game_path.split("/")) + ext if root and game_path else ""


def extra_image(context, ident):
    """(local PNG, game path) of an extra's picture (browse.py)."""
    from . import _root
    try:
        x = extras()[int(ident.split(":", 1)[1])]
    except (ValueError, IndexError):
        return "", ""
    return _file(_root(context), x["image"], ".png"), x["image"]


def pick_extra(context, ident):
    context.scene.ft_team_extra = ident.split(":", 1)[1]


def _items(tab):
    def f(self, context):
        context = context or bpy.context
        cat = _tab_catalog(context, tab)
        hit = _items_memo.get(tab)
        if hit is not None and hit[0] is cat:
            return hit[1]
        side = "weap" if tab == "weap" else "cloth"
        out = [(NONE, "No team filter", "Show everything (use the search box or the lists below)", "FILTER", 0),
               (ALL, "All esports teams", "Every team's bundle", "OUTLINER_COLLECTION", 1)]
        keys = {k for k in cat if k != LEAGUE and cat[k][side]}
        if tab == "cloth":
            keys |= {x["team"] for x in extras()}
        for i, k in enumerate(sorted(keys, key=team_name)):
            n = len(cat.get(k, {}).get(side, ())) + (len(extras_of(k)) if tab == "cloth" else 0)
            out.append((k, f"{team_name(k)} ({n})", f"{team_name(k)} esports bundle", "COMMUNITY", 10 + i))
        if cat.get(LEAGUE, {}).get(side):
            out.append((LEAGUE, f"Ranked League ({len(cat[LEAGUE][side])})", "League Gold / Platinum / Ruby / Emerald rewards",
                        "SORTALPHA", 5))
        _keep[:] = _keep[-16:] + [out]
        _items_memo[tab] = (cat, out)
        return out
    return f


def results_for(context, tab, key):
    """[(ident, name, detail, ready, icon)] of a team (or all esports) for this tab, ready for the result list."""
    cat = _tab_catalog(context, tab)
    pool = set(cat) | ({x["team"] for x in extras()} if tab == "cloth" else set())
    keys = sorted((k for k in pool if k != LEAGUE), key=team_name) if key == ALL else [key]
    out = []
    for k in keys:
        grp = cat.get(k) or {"weap": [], "cloth": []}
        label = team_name(k)
        if tab == "weap":
            for wid, sid, sname, wname in sorted(grp["weap"], key=lambda x: x[3]):
                if " " not in sname.strip():                 # unnamed skins carry their folder name
                    sname = f"{label} Weapon"
                out.append((f"{wid}|{sid}", sname, f"{wname} · {label}" if key == ALL else wname, -1, "BRUSH_DATA"))
            continue
        from . import library
        for i, e in sorted(grp["cloth"], key=lambda x: (x[1]["kind"] != "outfit", x[1].get("slot", ""), x[1].get("name", ""))):
            nm = _label(library.display_name(e), _season(e.get("folder", "")))
            if e["kind"] == "outfit":
                out.append((f"outfit:{i}", nm, f"Outfit · {label}" if key == ALL else "Outfit", -1, "OUTLINER_COLLECTION"))
            else:
                out.append((f"item:{i}", nm, f"{e.get('slot', '')} · {label}" if key == ALL else e.get("slot", ""), -1, "MATCLOTH"))
        if k != LEAGUE:
            for i, x in extras_of(k):
                out.append((f"extra:{i}", _label(x["name"], x["season"]),
                            KIND_LABEL[x["kind"]] + (f" · {label}" if key == ALL else ""), -1, KIND_ICON[x["kind"]]))
    return out


# ── bundle: everything of one team, with one Export Now for what's missing ──
def _bundle(context, key):
    """(game paths for the exporter of what isn't exported yet, total items, missing items) for a team."""
    from . import _root, clothing_tab, exporter, library, library_ui, weapons as W
    root = _root(context)
    memo = _bundle_memo.get((root, key))
    if memo is not None:
        return memo
    paths, total, missing = [], 0, 0
    cat = {tab: _tab_catalog(context, tab).get(key, {"weap": [], "cloth": []}) for tab in ("weap", "cloth")}
    lib = library_ui._get_lib(context)
    for _i, e in cat["cloth"]["cloth"]:
        pieces = library.outfit_items(lib, e) if e["kind"] == "outfit" and lib else [e]
        for pc in pieces:
            if not pc or not pc.get("da"):
                continue
            total += 1
            da = os.path.join(root, pc["da"])
            if not os.path.isfile(da):
                missing += 1
                paths += clothing_tab.export_paths(root, da)
    for wid, sid, _n, _w in cat["weap"]["weap"]:
        w = W.weapon_by_id(root, wid)
        sk = W.skin_by_id(root, w, sid) if w else None
        if not sk:
            continue
        total += 1
        if not (sk.get("path") and os.path.isfile(sk["path"])):
            missing += 1
            sp = sk.get("path") or os.path.join(root, sid)
            paths += [exporter.top_level(root, w["dir"]), exporter.rel_path(root, sp)]
    for _i, x in extras_of(key):
        total += 1
        if not os.path.isfile(_file(root, x["da"], ".json")):
            missing += 1
            paths.append(x["da"] + ".uasset")
    result = list(dict.fromkeys(paths)), total, missing
    if lib:                        # with no library loaded the outfits above were only partly counted
        _bundle_memo[(root, key)] = result
    return result


def _on_team(tab):
    def upd(self, context):
        if _busy["on"]:
            return
        sc = context.scene
        key = getattr(sc, f"ft_{tab}_team")
        _bundle_memo.clear()              # picking a team always shows fresh export status
        _busy["on"] = True
        try:
            setattr(sc, f"ft_{tab}_query", "")
            res = getattr(sc, f"ft_{tab}_results")
            res.clear()
            sc.ft_team_extra = ""
            if key != NONE:
                for ident, name, detail, ready, icon in results_for(context, tab, key):
                    r = res.add()
                    r.ident, r.name, r.detail, r.ready, r.kind_icon = ident, name, detail, ready, icon
        finally:
            _busy["on"] = False
    return upd


def on_query(context, tab):
    """Typing in the search box leaves team mode (called by search.run)."""
    if _busy["on"] or not hasattr(context.scene, f"ft_{tab}_team"):
        return
    if getattr(context.scene, f"ft_{tab}_team") != NONE and getattr(context.scene, f"ft_{tab}_query").strip():
        _busy["on"] = True
        try:
            setattr(context.scene, f"ft_{tab}_team", NONE)
        finally:
            _busy["on"] = False


def team_active(context, tab):
    return getattr(context.scene, f"ft_{tab}_team", NONE) != NONE


def _draw_extra(layout, context):
    from . import _root, ui
    sc = context.scene
    if not sc.ft_team_extra:
        return
    try:
        x = extras()[int(sc.ft_team_extra)]
    except (ValueError, IndexError):
        return
    root = _root(context)
    box = layout.box()
    box.label(text=_label(x["name"], x["season"]), icon=KIND_ICON[x["kind"]])
    box.label(text=f"{KIND_LABEL[x['kind']]} · {team_name(x['team'])}")
    img = _file(root, x["image"], ".png")
    if img and os.path.isfile(img):
        ui.draw_preview(box, img)
    ok = os.path.isfile(_file(root, x["da"], ".json"))
    ui.draw_status(box, 2 if ok else 0, "Exported" if ok else "Not exported", export=[x["da"] + ".uasset"], what=x["name"])
    if x["kind"] == "gadget":
        box.label(text="Import gadget skins from the Weapons tab", icon="INFO")
    elif ok:
        box.label(text="Browse only: this item type has no import yet", icon="INFO")


def draw(layout, context, tab):
    from . import _root, exporter
    sc = context.scene
    layout.prop(sc, f"ft_{tab}_team", text="Team", icon="COMMUNITY")
    key = getattr(sc, f"ft_{tab}_team", NONE)
    if key in (NONE, ALL, LEAGUE) or not _root(context):
        return
    try:
        paths, total, missing = _bundle(context, key)
    except Exception:                                  # a half-set-up library must not break the panel
        return
    layout.label(text=f"{team_name(key)} bundle: {total - missing}/{total} exported",
                 icon="CHECKMARK" if not missing else "EXPORT")
    if missing:
        exporter.draw(layout, paths, f"{team_name(key)} bundle")
    if tab == "cloth":
        _draw_extra(layout, context)


def register():
    for tab in ("weap", "cloth"):
        setattr(bpy.types.Scene, f"ft_{tab}_team", EnumProperty(
            name="Team", items=_items(tab), update=_on_team(tab),
            description="Esports team bundles (jerseys, outfits, weapon skins, gadgets, emotes…) and ranked League rewards"))
    bpy.types.Scene.ft_team_extra = StringProperty(options={"SKIP_SAVE"})


def unregister():
    for tab in ("weap", "cloth"):
        if hasattr(bpy.types.Scene, f"ft_{tab}_team"):
            delattr(bpy.types.Scene, f"ft_{tab}_team")
    if hasattr(bpy.types.Scene, "ft_team_extra"):
        del bpy.types.Scene.ft_team_extra
    clear_cache()
