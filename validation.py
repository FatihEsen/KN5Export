# Assetto Corsa KN5 Studio - Car-folder cross validation
# Catches the mistakes that make a car "damaged" in-game even when the KN5
# itself is byte-valid: missing data/lods.ini, dangling mesh/material names in
# INIs, asymmetric wheel rigs, tyre-radius vs mesh mismatch, root-name drift.
# Compatible with Blender 3.6 LTS, 4.x and 5.x. Pure logic is UI-free so the
# exporter can reuse it (non-blocking warnings).

import bpy
import configparser
import json
import os
import re
from typing import Dict, List, Optional, Set, Tuple

try:
    from .constants import NODE_TYPE_DUMMY
except (ImportError, ValueError):
    from constants import NODE_TYPE_DUMMY  # noqa: F401  (kept for future node checks)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def find_car_dir(context) -> Optional[str]:
    """Best-effort car folder: dir of the .blend or upward hierarchy if it contains data/."""
    blend = bpy.data.filepath
    if blend:
        folder = os.path.dirname(os.path.abspath(blend))
        curr = folder
        for _ in range(4):
            if os.path.isdir(os.path.join(curr, "data")):
                return curr
            parent = os.path.dirname(curr)
            if parent == curr:
                break
            curr = parent

    fallbacks = [
        r"D:\Saved Games\SteamLibrary\steamapps\common\assettocorsa\content\cars\2010_symbol",
        r"C:\Users\Fatih\Desktop\2010_symbol",
        r"D:\Saved Games\SteamLibrary\steamapps\common\assettocorsa\content\cars\my_custom_car",
        r"C:\Users\Fatih\Desktop\thalia",
        r"D:\Saved Games\SteamLibrary\steamapps\common\assettocorsa\content\cars\thalia",
    ]
    for fb in fallbacks:
        if os.path.isdir(os.path.join(fb, "data")):
            return fb

    return None


def _read_ini(path: str):
    cp = configparser.ConfigParser(inline_comment_prefixes=(';', '#'), strict=False)
    cp.optionxform = str  # keep case: AC keys are case-sensitive
    try:
        with open(path, 'r', encoding='utf-8', errors='ignore') as fh:
            cp.read_file(fh)
        return cp
    except Exception:
        return None


def _names_in_ini(path: str) -> List[str]:
    """All comma-separated NAME= values in an INI file (inline ;-comments stripped)."""
    out: List[str] = []
    try:
        with open(path, encoding='utf-8', errors='ignore') as fh:
            for line in fh:
                line = line.split(';', 1)[0].split('#', 1)[0]
                m = re.match(r'\s*NAME\s*=\s*(.+?)\s*$', line)
                if m:
                    out.extend(n.strip() for n in m.group(1).split(',') if n.strip())
    except OSError:
        pass
    return out


def _file_refs_in_ini(path: str) -> List[str]:
    out: List[str] = []
    try:
        with open(path, encoding='utf-8', errors='ignore') as fh:
            for line in fh:
                m = re.match(
                    r'\s*[A-Za-z_][A-Za-z0-9_]*\s*=\s*([A-Za-z0-9_.\-]+\.(?:lut|rto|ini|kn5|bank))\s*(?:[;\s].*)?$',
                    line.rstrip('\n'))
                if m:
                    out.append(m.group(1))
    except OSError:
        pass
    return out


def _scene_sets(context) -> Tuple[Set[str], Set[str]]:
    objs = {o.name for o in context.scene.objects}
    mats = {m.name for m in bpy.data.materials}
    return objs, mats


# ---------------------------------------------------------------------------
# main validation (pure logic, no UI calls)
# ---------------------------------------------------------------------------

def validate_car(context, car_dir: Optional[str] = None) -> Tuple[List[str], List[str]]:
    """Returns (issues, warnings). Issues break the car in-game, warnings are risky."""
    issues: List[str] = []
    warnings: List[str] = []
    if car_dir is None:
        car_dir = find_car_dir(context)
    if not car_dir:
        return issues, ["Car folder not found (save the .blend inside the car folder to enable data checks)."]

    data_dir = os.path.join(car_dir, "data")
    objs, mats = _scene_sets(context)
    both = objs | mats

    # --- 1. data/lods.ini: AC reads the LOD list from data/, NOT from root.
    #     Missing file  =>  "car is damaged, LODs list is missing".
    lods = os.path.join(data_dir, "lods.ini")
    if not os.path.isfile(lods):
        issues.append("data/lods.ini is MISSING (AC reads LODs from data/, root lods.ini is ignored) "
                      "=> car shows as damaged ('LODs list is missing').")
    else:
        cp = _read_ini(lods)
        lods_ok = False
        if cp:
            for sec in cp.sections():
                if sec.upper().startswith("LOD_") and cp.has_option(sec, "FILE"):
                    kn5 = cp.get(sec, "FILE").strip()
                    if os.path.isfile(os.path.join(car_dir, kn5)):
                        lods_ok = True
                    else:
                        issues.append(f"data/lods.ini [{sec}] FILE='{kn5}' not found in car folder.")
        if cp and not lods_ok and not issues:
            warnings.append("data/lods.ini has no resolvable [LOD_*] FILE entry.")

    # --- 2. required data files
    for req in ("car.ini", "engine.ini", "drivetrain.ini", "tyres.ini", "suspensions.ini"):
        if not os.path.isfile(os.path.join(data_dir, req)):
            issues.append(f"data/{req} is missing.")

    # --- 3. dangling file references (*.lut / *.rto / *.ini) in data/*.ini
    #     NOTE: lods.ini FILE paths resolve against the CAR folder, the rest against data/.
    if os.path.isdir(data_dir):
        for fn in sorted(os.listdir(data_dir)):
            if not fn.endswith(".ini"):
                continue
            fn_low = fn.lower()
            if any(k in fn_low for k in [" - copy", " - c-pia", " - c?pia", " - kopya", "backup", ".bak"]):
                continue
            base = car_dir if fn == "lods.ini" else data_dir
            for ref in _file_refs_in_ini(os.path.join(data_dir, fn)):
                if not os.path.isfile(os.path.join(base, ref)):
                    issues.append(f"data/{fn} references missing file '{ref}'.")

    # --- 4. mesh/material NAME references vs the blend scene
    def check_names(ini_rel: str, mesh_only: bool, level: str):
        p = os.path.join(car_dir, ini_rel)
        if not os.path.isfile(p):
            return
        pool = objs if mesh_only else both
        pool_lower = {k.lower(): k for k in pool}
        pool_norm = {k.lower().replace("_", ""): k for k in pool}

        for n in _names_in_ini(p):
            if n.lower().endswith(".ksanim"):
                continue  # animation file reference, not a mesh/material

            # Driver 3D model (e.g. driver_no_HANS) and driver bone tags (DRIVER:...)
            # are external assets loaded from content/driver/, not from the car's .blend file
            if n.upper().startswith("DRIVER") or ":" in n:
                continue

            # Exact match
            if n in pool:
                continue

            # Case-insensitive or normalized match (e.g. FRONT_BUMPER vs Front_Bumper, MOTORHOOD vs Motor_Hood)
            n_low = n.lower()
            n_norm = n_low.replace("_", "")
            if n_low in pool_lower or n_norm in pool_norm:
                continue

            (issues if level == "issue" else warnings).append(
                f"{ini_rel}: '{n}' not found in .blend ({'mesh' if mesh_only else 'mesh/material'}).")

    check_names("data/lights.ini", True, "issue")        # flare dummies must be meshes
    check_names("data/brakes.ini", True, "issue")        # brake disc meshes
    check_names("data/mirrors.ini", True, "warning")     # missing => no mirrors, tolerated
    check_names("data/blurred_objects.ini", True, "warning")
    check_names("data/driver3d.ini", True, "warning")
    check_names("data/damage.ini", True, "warning")       # donor leftovers are common
    check_names("extension/ext_config.ini", False, "warning")  # CSP matches mesh OR material

    # --- 5. wheel rig: presence + L/R symmetry + sizes vs physics
    corners = ["LF", "RF", "LR", "RR"]
    for c in corners:
        if f"WHEEL_{c}" not in objs:
            issues.append(f"WHEEL_{c} dummy is missing.")
        if f"SUSP_{c}" not in objs:
            warnings.append(f"SUSP_{c} dummy is missing (calipers/discs may spin with wheels).")
        parts = [f"WHEEL_MESH_{c}", f"RIM_{c}", f"TYRE_{c}", f"TIRE_{c}"]
        if not any(p in objs for p in parts):
            issues.append(f"No tyre/rim mesh found for corner {c} (need one of {parts}).")
        if f"DISC_{c}" not in objs:
            warnings.append(f"DISC_{c} brake disc mesh is missing.")
    for a, b in (("LF", "RF"), ("LR", "RR")):
        oa = context.scene.objects.get(f"WHEEL_{a}")
        ob = context.scene.objects.get(f"WHEEL_{b}")
        if oa and ob:
            pa, pb = oa.matrix_world.translation, ob.matrix_world.translation
            if abs(pa.x + pb.x) > 0.005 or abs(pa.y - pb.y) > 0.005 or abs(pa.z - pb.z) > 0.005:
                issues.append(
                    f"WHEEL_{a}/WHEEL_{b} are not L/R symmetric "
                    f"({tuple(round(v, 3) for v in pa)} vs {tuple(round(v, 3) for v in pb)}).")

    # tyre mesh radius vs tyres.ini RADIUS
    radii = []
    for c in corners:
        candidates = [
            f"WHEEL_MESH_{c}", f"TYRE_{c}", f"TIRE_{c}",
            f"WHEEL_{c}_001", f"WHEEL_{c}.001", f"WHEEL_{c}_MESH",
            f"RIM_{c}"
        ]
        corner_radii = []
        for cand in candidates:
            o = context.scene.objects.get(cand)
            if o and o.type == 'MESH':
                corner_radii.append(max(o.dimensions.y, o.dimensions.z) / 2.0)
        w_dummy = context.scene.objects.get(f"WHEEL_{c}")
        if w_dummy:
            for child in w_dummy.children:
                if child.type == 'MESH':
                    corner_radii.append(max(child.dimensions.y, child.dimensions.z) / 2.0)
        if corner_radii:
            radii.append(max(corner_radii))
    mesh_r = max(radii) if radii else None
    tyres_ini = _read_ini(os.path.join(data_dir, "tyres.ini"))
    if mesh_r and tyres_ini:
        for sec in tyres_ini.sections():
            if tyres_ini.has_option(sec, "RADIUS"):
                try:
                    ini_r = float(tyres_ini.get(sec, "RADIUS"))
                except ValueError:
                    continue
                if abs(mesh_r - ini_r) > 0.015:
                    warnings.append(
                        f"Tyre mesh radius {mesh_r:.3f}m vs tyres.ini [{sec}] RADIUS={ini_r:.3f}m "
                        f"(wheels will sink/float).")
                    break

    if tyres_ini:
        req_compound_keys = {"RATE", "DAMP", "WIDTH", "RADIUS"}
        for sec in tyres_ini.sections():
            sec_up = sec.upper()
            if (sec_up.startswith("FRONT") or sec_up.startswith("REAR")) and not sec_up.startswith("THERMAL"):
                sec_opts = {opt.upper() for opt in tyres_ini.options(sec)}
                missing = req_compound_keys - sec_opts
                if missing:
                    issues.append(
                        f"data/tyres.ini [{sec}] is missing essential physics keys: {', '.join(sorted(missing))} "
                        f"(causes Assetto Corsa to CRASH on 'initPhysics').")

    # model track vs suspensions.ini TRACK
    susp = _read_ini(os.path.join(data_dir, "suspensions.ini"))
    if susp:
        for (a, b), side in ((("LF", "RF"), "FRONT"), (("LR", "RR"), "REAR")):
            oa = context.scene.objects.get(f"WHEEL_{a}")
            ob = context.scene.objects.get(f"WHEEL_{b}")
            if oa and ob and susp.has_section(side) and susp.has_option(side, "TRACK"):
                try:
                    ini_t = float(susp.get(side, "TRACK"))
                except ValueError:
                    continue
                model_t = abs(oa.matrix_world.translation.x - ob.matrix_world.translation.x)
                if abs(model_t - ini_t) > 0.03:
                    warnings.append(
                        f"Model {side} track {model_t:.3f}m vs suspensions.ini TRACK={ini_t:.3f}m "
                        f"(wheels will sit inboard/outboard of arches).")

    # --- 5b. body centering: the biggest mesh (body shell) must share the
    #     wheels' lateral center, otherwise wheels sit offset in the arches.
    big = None
    big_n = 0
    for o in context.scene.objects:
        if o.type == 'MESH' and not o.name.startswith("__"):
            p = o.parent
            under_wheel = False
            while p:
                if p.name.startswith("WHEEL_") or p.name.startswith("SUSP_"):
                    under_wheel = True
                    break
                p = p.parent
            if not under_wheel and len(o.data.vertices) > big_n:
                big, big_n = o, len(o.data.vertices)
    if big:
        from mathutils import Vector as _V
        ws = [big.matrix_world @ _V(v) for v in big.bound_box]
        body_cx = sum(w.x for w in ws) / 8.0
        wlf = context.scene.objects.get("WHEEL_LF")
        wrf = context.scene.objects.get("WHEEL_RF")
        if wlf and wrf:
            wheel_cx = (wlf.matrix_world.translation.x + wrf.matrix_world.translation.x) / 2.0
            if abs(body_cx - wheel_cx) > 0.02:
                issues.append(
                    f"Body shell '{big.name}' center x={body_cx:.3f} is "
                    f"{abs(body_cx - wheel_cx) * 100:.0f}cm off the wheel center "
                    f"x={wheel_cx:.3f} (car is not centered, wheels sit sideways in arches).")

    # --- 6. ui sanity
    ui_car = os.path.join(car_dir, "ui", "ui_car.json")
    if not os.path.isfile(ui_car):
        issues.append("ui/ui_car.json is missing.")
    else:
        try:
            with open(ui_car, encoding='utf-8') as fh:
                json.load(fh)
        except Exception as exc:
            issues.append(f"ui/ui_car.json is not valid JSON: {exc}")

    return issues, warnings


def check_root_name(output_path: str, blend_path: str) -> Optional[str]:
    """Warn when the export filename (=> old root behavior) drifts from the car (.blend) name."""
    out_base = os.path.splitext(os.path.basename(output_path))[0]
    blend_base = os.path.splitext(os.path.basename(blend_path))[0] if blend_path else ""
    if blend_base and out_base != blend_base:
        return (f"Output '{out_base}.kn5' differs from car name '{blend_base}' (.blend). "
                f"Root node uses '{blend_base}'; rename the file to '{blend_base}.kn5'.")
    return None


# ---------------------------------------------------------------------------
# operator (UI)
# ---------------------------------------------------------------------------

class KN5_OT_ValidateCarForAC(bpy.types.Operator):
    """Cross-check .blend against the car folder: data/lods.ini, INI mesh refs, wheel symmetry, tyre sizes"""
    bl_idname = "kn5.validate_car_for_ac"
    bl_label = "Validate Car Folder for AC"
    bl_description = "Verify the car actually launches in AC: data/lods.ini, INI references, wheels, tyres"

    def execute(self, context):
        car_dir = find_car_dir(context)
        issues, warnings = validate_car(context, car_dir)
        lines = [f"=== KN5 Car Validation ({car_dir or 'no car folder found'}) ===", ""]
        if issues:
            lines.append(f"ISSUES ({len(issues)}) - car may show as damaged:")
            lines += [f"  X {s}" for s in issues]
            lines.append("")
        if warnings:
            lines.append(f"WARNINGS ({len(warnings)}):")
            lines += [f"  ! {s}" for s in warnings[:20]]
            if len(warnings) > 20:
                lines.append(f"  ... and {len(warnings) - 20} more.")
            lines.append("")
        if not issues and not warnings:
            lines.append("CLEAN - nothing found that would break the car in-game.")
        print("\n".join(lines))
        if issues:
            self.report({'ERROR'}, f"{len(issues)} issue(s) - see System Console.")
        elif warnings:
            self.report({'WARNING'}, f"{len(warnings)} warning(s) - see System Console.")
        else:
            self.report({'INFO'}, "Car folder is clean.")
        return {'FINISHED'}


REGISTER_CLASSES = (
    KN5_OT_ValidateCarForAC,
)


def register():
    for cls in REGISTER_CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(REGISTER_CLASSES):
        try:
            bpy.utils.unregister_class(cls)
        except Exception:
            pass
