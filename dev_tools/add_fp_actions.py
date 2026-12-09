"""Add the in-hand action animations (reload, tactical reload, mag swap, inspect intro/outro) to poses.json.

    python -I dev_tools/add_fp_actions.py <Exports root>

Reads each first-person bundle already listed in poses.json (fp -> bundle game path), opens the bundle's
exported JSON under <Exports root> and appends the extra WeaponAnimations entries to that bundle's "anims".
Idempotent: entries already present are skipped.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
POSES = os.path.join(HERE, "..", "finals_texturer", "data", "poses.json")
KINDS = (("Reload", "Reload (empty)"), ("ReloadTactical", "Reload (tactical)"), ("BoltAction", "Swap magazine"),
         ("InspectWeaponIntro", "Inspect: start"), ("InspectWeaponOutro", "Inspect: end"))


def game_path(p):
    p = p.split(".")[0]
    return "Discovery/Content/" + p[len("/Game/"):] if p.startswith("/Game/") else p


def main(root):
    data = json.load(open(POSES, encoding="utf-8"))
    added = missing = 0
    for w in data["weapons"].values():
        for gp, b in (w.get("fp") or {}).items():
            f = os.path.join(root, *gp.split("/")) + ".json"
            if not os.path.isfile(f):
                missing += 1
                continue
            have = {p for _l, p in b["anims"]}
            wa = {}
            for o in json.load(open(f, encoding="utf-8")):
                wa.update((o.get("Properties") or {}).get("WeaponAnimations") or {})
            for key, label in KINDS:
                v = wa.get(key)
                p = game_path((v or {}).get("ObjectPath") or "") if isinstance(v, dict) else ""
                if p and p not in have:
                    have.add(p)
                    b["anims"].append([label, p])
                    added += 1
    with open(POSES, "w", encoding="utf-8") as fh:
        json.dump(data, fh, separators=(",", ":"))
    print(f"added {added} animations; bundles without exported JSON: {missing}")


if __name__ == "__main__":
    main(sys.argv[1])
