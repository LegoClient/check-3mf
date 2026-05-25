#!/usr/bin/env python3
"""
check_3mf.py  –  Bambu Lab 3MF Print-Settings Checker & Auto-Fixer
Drag a .3mf file onto this script in Windows Explorer to analyse it.
"""

import sys
import os
import json
import zipfile
import shutil
from pathlib import Path

# ═══════════════════════════════════════════════════════════════════════════════
#  NOZZLE-AWARE THRESHOLDS
# ═══════════════════════════════════════════════════════════════════════════════

NOZZLE_PROFILES = {
    0.2: {
        "max_outer_wall_speed":  80,
        "max_top_surface_speed": 60,
        "max_pla_temp":          215,
        "max_layer_height":      0.18,
        "petg_not_recommended":  True,
    },
    0.4: {
        "max_outer_wall_speed":  100,
        "max_top_surface_speed": 80,
        "max_pla_temp":          220,
        "max_petg_temp":         245,
        "max_layer_height":      0.30,
        "petg_not_recommended":  False,
    },
}

FILAMENT_TEMP_RANGES = {
    "PLA":  (190, 225),
    "PETG": (230, 245),
    "TPU":  (220, 240),
    "ABS":  (240, 260),
    "ASA":  (240, 260),
    "PA":   (260, 290),
    "PC":   (260, 280),
}

# Filament type → target auto-fix temperature
FILAMENT_TARGET_TEMP = {
    "PLA":  210,
    "PETG": 240,
}

# Settings filenames to search inside the ZIP, in priority order
SETTINGS_CANDIDATES = [
    "Metadata/project_settings.config",
    "Metadata/print_profile.config",
    "Metadata/model_settings.config",
]

# ═══════════════════════════════════════════════════════════════════════════════
#  ANSI COLOURS  (Windows 10+ supports them in modern terminals)
# ═══════════════════════════════════════════════════════════════════════════════

CYAN   = "\033[96m"
GREEN  = "\033[92m"
YELLOW = "\033[93m"
RED    = "\033[91m"
BOLD   = "\033[1m"
DIM    = "\033[2m"
RESET  = "\033[0m"


def enable_ansi_windows():
    """Enable ANSI escape codes and UTF-8 output on Windows console."""
    try:
        import ctypes
        kernel = ctypes.windll.kernel32
        kernel.SetConsoleMode(kernel.GetStdHandle(-11), 7)
    except Exception:
        pass
    # Ensure UTF-8 output so box-drawing characters print correctly
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


# ═══════════════════════════════════════════════════════════════════════════════
#  READING THE 3MF
# ═══════════════════════════════════════════════════════════════════════════════

def read_settings_from_3mf(path: str) -> tuple[dict, str]:
    """
    Extract the flat settings dict from a Bambu Lab .3mf file.
    Returns (settings_dict, settings_filename_in_zip).
    Bambu stores settings as a JSON array; we take [0] as the main settings object.
    """
    settings: dict = {}
    found_file: str = ""

    with zipfile.ZipFile(path, "r") as z:
        names = z.namelist()

        for candidate in SETTINGS_CANDIDATES:
            if candidate in names:
                raw = z.read(candidate).decode("utf-8", errors="replace")
                try:
                    loaded = json.loads(raw)
                    if isinstance(loaded, list):
                        for item in loaded:
                            if isinstance(item, dict):
                                settings.update(item)
                    elif isinstance(loaded, dict):
                        settings.update(loaded)
                    found_file = candidate
                    break
                except json.JSONDecodeError:
                    continue

    return settings, found_file


# ═══════════════════════════════════════════════════════════════════════════════
#  VALUE ACCESSORS
# ═══════════════════════════════════════════════════════════════════════════════

def _raw(settings: dict, key: str):
    v = settings.get(key)
    if isinstance(v, list):
        return v[0] if v else None
    return v


def fval(settings: dict, key: str, default=None) -> float | None:
    """Float value; handles string arrays, '%' suffixes, and missing keys."""
    v = _raw(settings, key)
    if v is None:
        return default
    try:
        s = str(v).strip().rstrip("%")
        return float(s)
    except (ValueError, TypeError):
        return default


def ival(settings: dict, key: str, default=None) -> int | None:
    v = fval(settings, key, default)
    return int(v) if v is not None else default


def sval(settings: dict, key: str, default: str = "") -> str:
    v = _raw(settings, key)
    return str(v).strip() if v is not None else default


def bval(settings: dict, key: str, default: bool = False) -> bool:
    v = _raw(settings, key)
    if v is None:
        return default
    if isinstance(v, bool):
        return v
    return str(v).strip() in ("1", "true", "True", "yes")


# ═══════════════════════════════════════════════════════════════════════════════
#  NOZZLE / FILAMENT DETECTION
# ═══════════════════════════════════════════════════════════════════════════════

def detect_nozzle(settings: dict) -> tuple[float, dict]:
    nozzle_dia = fval(settings, "nozzle_diameter", 0.4)
    closest = min(NOZZLE_PROFILES.keys(), key=lambda x: abs(x - nozzle_dia))
    return nozzle_dia, NOZZLE_PROFILES[closest]


def detect_filament(settings: dict) -> str:
    """Return a normalised filament type string like PLA, PETG, TPU ..."""
    # filament_type is usually an array: ["PLA Basic"]
    raw = settings.get("filament_type")
    if isinstance(raw, list) and raw:
        raw = raw[0]
    if not raw:
        raw = sval(settings, "filament_settings_id")
    if not raw:
        return "Unknown"

    raw_upper = str(raw).upper()
    for known in ("PLA", "PETG", "TPU", "ABS", "ASA", "PA", "PC"):
        if known in raw_upper:
            return known
    return str(raw).split()[0].strip()


def detect_profile_name(settings: dict) -> str:
    for key in ("print_settings_id", "preset_name", "process_preset", "name"):
        v = sval(settings, key)
        if v:
            return v
    return "Unknown profile"


# ═══════════════════════════════════════════════════════════════════════════════
#  CHECKS
# ═══════════════════════════════════════════════════════════════════════════════

def run_checks(settings: dict, nozzle_dia: float, np: dict, filament: str
               ) -> tuple[list, list]:
    """Return (issues_list, good_list)."""
    issues: list[dict] = []
    good:   list[str]  = []

    def flag(msg: str, current, recommended):
        issues.append({"msg": msg, "current": str(current), "recommended": str(recommended)})

    def ok(msg: str):
        good.append(msg)

    # -- Layer height vs nozzle ratio -----------------------------------------
    lh = fval(settings, "layer_height")
    if lh is not None:
        max_lh = np.get("max_layer_height", nozzle_dia * 0.75)
        ratio   = lh / nozzle_dia
        if ratio > 0.75:
            flag("Layer height > 75% of nozzle diameter",
                 f"{lh}mm ({ratio:.0%} of nozzle)",
                 f"<= {nozzle_dia * 0.75:.2f}mm (75% of {nozzle_dia}mm nozzle)")
        elif lh > max_lh:
            flag(f"Layer height exceeds max for {nozzle_dia}mm nozzle",
                 f"{lh}mm", f"<= {max_lh}mm")
        else:
            ok(f"Layer height {lh}mm ({ratio:.0%} of nozzle)")

    # -- Initial layer speed --------------------------------------------------
    ils = fval(settings, "initial_layer_speed")
    if ils is not None:
        if ils > 50:
            flag("Initial layer speed too high", f"{ils}mm/s", "<= 50mm/s")
        else:
            ok(f"Initial layer speed {ils}mm/s")

    # -- Seam position --------------------------------------------------------
    seam = sval(settings, "seam_position").lower()
    if seam:
        if seam not in ("aligned", "back", "rear"):
            flag("Seam position not optimal", seam, "aligned or back")
        else:
            ok(f"Seam position '{seam}'")

    # -- Elephant foot compensation -------------------------------------------
    efc = fval(settings, "elefant_foot_compensation")
    if efc is not None:
        if efc == 0.0:
            flag("Elephant foot compensation is 0", "0mm", "0.15mm recommended")
        else:
            ok(f"Elephant foot compensation {efc}mm")

    # -- Top shell layers -----------------------------------------------------
    top_layers = ival(settings, "top_shell_layers")
    if top_layers is not None:
        if top_layers < 5:
            flag("Top shell layers too low", top_layers, ">= 5")
        else:
            ok(f"Top shell layers {top_layers}")

    # -- Bottom shell layers --------------------------------------------------
    bot_layers = ival(settings, "bottom_shell_layers")
    if bot_layers is not None:
        if bot_layers < 4:
            flag("Bottom shell layers too low", bot_layers, ">= 4")
        else:
            ok(f"Bottom shell layers {bot_layers}")

    # -- Top surface pattern --------------------------------------------------
    tsp = sval(settings, "top_surface_pattern").lower()
    if tsp:
        if tsp not in ("monotonic", "monotonicline", "monotonic_line"):
            flag("Top surface pattern not optimal", tsp,
                 "monotonic or monotonicline")
        else:
            ok(f"Top surface pattern '{tsp}'")

    # -- Outer wall speed -----------------------------------------------------
    ow  = fval(settings, "outer_wall_speed")
    max_ow = np["max_outer_wall_speed"]
    if ow is not None:
        if filament == "TPU" and ow > 40:
            flag("TPU outer wall speed too high", f"{ow}mm/s", "<= 40mm/s for TPU")
        elif ow > max_ow:
            flag(f"Outer wall speed too high for {nozzle_dia}mm nozzle",
                 f"{ow}mm/s", f"<= {max_ow}mm/s")
        else:
            ok(f"Outer wall speed {ow}mm/s")

    # -- Inner wall speed -----------------------------------------------------
    iw = fval(settings, "inner_wall_speed")
    if iw is not None:
        if iw > 200:
            flag("Inner wall speed too high", f"{iw}mm/s", "<= 200mm/s")
        else:
            ok(f"Inner wall speed {iw}mm/s")

    # -- Bridge speed ---------------------------------------------------------
    bs = fval(settings, "bridge_speed")
    if bs is None:
        # Bambu sometimes calls this overhang_speed or bridge_flow — try fallback
        bs = fval(settings, "bridge_flow_ratio")
    if bs is not None:
        if bs > 50:
            flag("Bridge speed too high", f"{bs}mm/s", "<= 50mm/s")
        else:
            ok(f"Bridge speed {bs}mm/s")

    # -- Spiral vase mode -----------------------------------------------------
    if bval(settings, "spiral_mode"):
        flag("Spiral vase mode is ON — intentional?", "ON",
             "OFF (unless printing a single-wall vase)")

    # -- Prime tower (single-colour prints) -----------------------------------
    prime = bval(settings, "enable_prime_tower")
    # Detect colour count from filament_colour array length
    fc = settings.get("filament_colour", [])
    colour_count = len(fc) if isinstance(fc, list) else 1
    if prime and colour_count <= 1:
        flag("Prime tower enabled for single-colour print", "ON", "OFF")
    elif not prime:
        ok("Prime tower OFF")

    # -- Material-specific temperatures ---------------------------------------
    raw_temps = settings.get("nozzle_temperature")
    if isinstance(raw_temps, list):
        temps_to_check = raw_temps[:max(1, colour_count)]
    elif raw_temps is not None:
        temps_to_check = [raw_temps]
    else:
        temps_to_check = []

    for idx, t_raw in enumerate(temps_to_check):
        try:
            temp = float(str(t_raw).strip())
        except (ValueError, TypeError):
            continue

        slot = f"filament {idx + 1}" if len(temps_to_check) > 1 else "nozzle"
        ft_upper = filament.upper()

        if ft_upper in FILAMENT_TEMP_RANGES:
            lo, hi = FILAMENT_TEMP_RANGES[ft_upper]
            if not (lo <= temp <= hi):
                flag(f"{filament} temp out of range ({slot})",
                     f"{temp}°C", f"{lo}–{hi}°C")
            else:
                ok(f"{filament} temp {temp}°C ({slot}) in range {lo}–{hi}°C")

        # Nozzle-specific upper limits
        if ft_upper == "PLA":
            max_pla = np.get("max_pla_temp", 225)
            if temp > max_pla:
                flag(f"PLA temp too high for {nozzle_dia}mm nozzle ({slot})",
                     f"{temp}°C", f"<= {max_pla}°C")

        if ft_upper == "PETG":
            if np.get("petg_not_recommended"):
                flag(f"PETG not recommended with {nozzle_dia}mm nozzle",
                     filament, "Use PLA or switch to 0.4mm nozzle")
            else:
                max_petg = np.get("max_petg_temp", 245)
                if temp > max_petg:
                    flag(f"PETG temp too high for {nozzle_dia}mm nozzle ({slot})",
                         f"{temp}°C", f"<= {max_petg}°C")

    # -- Brim -----------------------------------------------------------------
    brim_type  = sval(settings, "brim_type").lower()
    brim_width = fval(settings, "brim_width", 0.0)
    no_brim = brim_type in ("no_brim", "none", "") or brim_width == 0
    if no_brim:
        flag("No brim — may cause adhesion issues on small prints",
             brim_type or "none", "brim_width >= 5mm for small parts")
    else:
        ok(f"Brim set: {brim_type} {brim_width}mm")

    return issues, good


# ═══════════════════════════════════════════════════════════════════════════════
#  AUTO-FIXES
# ═══════════════════════════════════════════════════════════════════════════════

def apply_fixes(settings: dict, nozzle_dia: float, np: dict, filament: str,
                fix_all: bool = False) -> list[dict]:
    """
    Modify *settings* in-place.
    Returns list of dicts {label, key, before, after}.
    If fix_all=True, also fixes settings that normally require manual attention.
    """
    fixes: list[dict] = []

    def fix(key: str, new_val, label: str):
        old = settings.get(key, "not set")
        if isinstance(old, list):
            before_display = old[0] if old else "not set"
            settings[key] = [str(new_val)] * len(old) if old else [str(new_val)]
        else:
            before_display = old
            # Match original type if possible
            if isinstance(old, str):
                settings[key] = str(new_val)
            elif isinstance(old, (int, float)):
                settings[key] = type(old)(new_val)
            else:
                settings[key] = new_val
        fixes.append({"key": key, "label": label,
                       "before": before_display, "after": new_val})

    ft_upper = filament.upper()

    # -- Nozzle temp by filament type -----------------------------------------
    if ft_upper in FILAMENT_TARGET_TEMP:
        target = FILAMENT_TARGET_TEMP[ft_upper]
        cur = fval(settings, "nozzle_temperature")
        if cur is None or abs(cur - target) > 0.5:
            fix("nozzle_temperature", target,
                f"{filament} nozzle temp → {target}°C")

    # -- Infill pattern → gyroid ----------------------------------------------
    infill_pat = sval(settings, "sparse_infill_pattern").lower()
    if infill_pat and infill_pat != "gyroid":
        fix("sparse_infill_pattern", "gyroid", f"Infill pattern '{infill_pat}' → gyroid")

    # -- Infill density ≥ 25% -------------------------------------------------
    density = fval(settings, "sparse_infill_density")
    if density is not None and density < 25:
        new_d = "25%"
        raw_d = settings.get("sparse_infill_density")
        # Keep format consistent (e.g. "15%" stays as string)
        fix("sparse_infill_density",
            new_d if isinstance(raw_d, str) and "%" in str(raw_d) else 25,
            f"Infill density {density:.0f}% → 25%")

    # -- Wall loops ≥ 4 -------------------------------------------------------
    walls = ival(settings, "wall_loops")
    if walls is not None and walls < 4:
        fix("wall_loops", 4, f"Wall loops {walls} → 4")

    # -- Top surface speed ----------------------------------------------------
    max_tss = np["max_top_surface_speed"]
    tss     = fval(settings, "top_surface_speed")
    if tss is not None and tss > max_tss:
        fix("top_surface_speed", max_tss,
            f"Top surface speed {tss:.0f} → {max_tss}mm/s")

    # -- Prime tower → off -----------------------------------------------------
    if bval(settings, "enable_prime_tower"):
        fix("enable_prime_tower", 0, "Prime tower → OFF")

    # -- Initial layer height -------------------------------------------------
    ilh = fval(settings, "initial_layer_height")
    if ilh is not None and ilh < 0.15:
        fix("initial_layer_height", 0.2,
            f"Initial layer height {ilh}mm → 0.2mm")

    # -- Brim width ------------------------------------------------------------
    brim_w    = fval(settings, "brim_width", 0.0)
    brim_type = sval(settings, "brim_type").lower()
    if brim_w < 5:
        fix("brim_width", 8, f"Brim width {brim_w}mm → 8mm")
        if brim_type in ("no_brim", "none", ""):
            fix("brim_type", "outer_only", "Brim type → outer_only")

    # -- Outer wall speed -----------------------------------------------------
    max_ow = np["max_outer_wall_speed"]
    ow     = fval(settings, "outer_wall_speed")
    if ow is not None and ow > max_ow:
        fix("outer_wall_speed", max_ow,
            f"Outer wall speed {ow:.0f} → {max_ow}mm/s")

    # -- Bridge speed ---------------------------------------------------------
    bs = fval(settings, "bridge_speed")
    if bs is not None and bs > 50:
        fix("bridge_speed", 50, f"Bridge speed {bs:.0f} → 50mm/s")

    # -- Elephant foot compensation --------------------------------------------
    efc = fval(settings, "elefant_foot_compensation")
    if efc is not None and efc == 0.0:
        fix("elefant_foot_compensation", 0.15,
            "Elephant foot compensation 0 → 0.15mm")

    # =========================================================================
    # FIX-ALL extras  (only when user opts in)
    # =========================================================================
    if fix_all:

        # Layer height → 75% of nozzle max
        lh     = fval(settings, "layer_height")
        max_lh = np.get("max_layer_height", round(nozzle_dia * 0.75, 2))
        if lh is not None and lh > max_lh:
            fix("layer_height", max_lh,
                f"Layer height {lh}mm → {max_lh}mm (75% of {nozzle_dia}mm nozzle)")

        # Initial layer speed → 50mm/s
        ils = fval(settings, "initial_layer_speed")
        if ils is not None and ils > 50:
            fix("initial_layer_speed", 50,
                f"Initial layer speed {ils:.0f} → 50mm/s")

        # Seam position → aligned
        seam = sval(settings, "seam_position").lower()
        if seam and seam not in ("aligned", "back", "rear"):
            fix("seam_position", "aligned",
                f"Seam position '{seam}' → aligned")

        # Top shell layers → 5
        top_layers = ival(settings, "top_shell_layers")
        if top_layers is not None and top_layers < 5:
            fix("top_shell_layers", 5,
                f"Top shell layers {top_layers} → 5")

        # Bottom shell layers → 4
        bot_layers = ival(settings, "bottom_shell_layers")
        if bot_layers is not None and bot_layers < 4:
            fix("bottom_shell_layers", 4,
                f"Bottom shell layers {bot_layers} → 4")

        # Top surface pattern → monotonic
        tsp = sval(settings, "top_surface_pattern").lower()
        if tsp and tsp not in ("monotonic", "monotonicline", "monotonic_line"):
            fix("top_surface_pattern", "monotonic",
                f"Top surface pattern '{tsp}' → monotonic")

        # Inner wall speed → 200mm/s
        iw = fval(settings, "inner_wall_speed")
        if iw is not None and iw > 200:
            fix("inner_wall_speed", 200,
                f"Inner wall speed {iw:.0f} → 200mm/s")

    return fixes


# ═══════════════════════════════════════════════════════════════════════════════
#  SAVE FIXED FILE
# ═══════════════════════════════════════════════════════════════════════════════

def save_fixed_3mf(src_path: str, updated_settings: dict,
                   settings_file_in_zip: str) -> Path | None:
    """
    Write a new .3mf (ZIP) with updated settings JSON.
    Saved as  <stem>_fixed.3mf  in the same folder as the original.
    Returns the Path of the saved file, or None on failure.
    """
    src = Path(src_path)
    dst = src.with_name(src.stem + "_fixed" + src.suffix)
    tmp = src.with_name(src.stem + "_tmp_working" + src.suffix)

    if not settings_file_in_zip:
        return None

    try:
        with zipfile.ZipFile(src, "r") as z_in:
            with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z_out:
                for item in z_in.namelist():
                    data = z_in.read(item)
                    if item == settings_file_in_zip:
                        raw = data.decode("utf-8", errors="replace")
                        try:
                            loaded = json.loads(raw)
                            if isinstance(loaded, list):
                                # Merge into every dict entry that overlaps our keys
                                for obj in loaded:
                                    if isinstance(obj, dict):
                                        for k, v in updated_settings.items():
                                            if k in obj:
                                                obj[k] = v
                                data = json.dumps(loaded,
                                                  indent=2,
                                                  ensure_ascii=False).encode("utf-8")
                            elif isinstance(loaded, dict):
                                loaded.update(updated_settings)
                                data = json.dumps(loaded,
                                                  indent=2,
                                                  ensure_ascii=False).encode("utf-8")
                        except json.JSONDecodeError:
                            pass  # Leave original bytes if JSON is broken
                    z_out.writestr(item, data)

        if dst.exists():
            dst.unlink()
        tmp.rename(dst)
        return dst

    except Exception as exc:
        if tmp.exists():
            tmp.unlink()
        print(f"  {RED}Error saving fixed file: {exc}{RESET}")
        return None


# ═══════════════════════════════════════════════════════════════════════════════
#  DISPLAY HELPERS
# ═══════════════════════════════════════════════════════════════════════════════

def banner(title: str, width: int = 62):
    bar = "-" * width
    print(f"\n{BOLD}{bar}{RESET}")
    print(f"{BOLD}  {title}{RESET}")
    print(f"{BOLD}{bar}{RESET}")


# ═══════════════════════════════════════════════════════════════════════════════
#  MAIN
# ═══════════════════════════════════════════════════════════════════════════════

def main():
    enable_ansi_windows()

    if len(sys.argv) < 2:
        print(f"\n{BOLD}Bambu Lab 3MF Checker & Auto-Fixer{RESET}")
        print("\nUsage: drag a .3mf file onto this script in Windows Explorer.")
        input("\nPress Enter to exit...")
        sys.exit(0)

    path = sys.argv[1]

    if not os.path.isfile(path):
        print(f"{RED}File not found: {path}{RESET}")
        input("\nPress Enter to exit...")
        sys.exit(1)

    if not path.lower().endswith(".3mf"):
        print(f"{YELLOW}Warning: file does not have a .3mf extension.{RESET}")

    print(f"\n{BOLD}{'='*62}{RESET}")
    print(f"{BOLD}  Bambu Lab 3MF Checker & Auto-Fixer{RESET}")
    print(f"{BOLD}{'='*62}{RESET}")
    print(f"  File: {DIM}{path}{RESET}\n")

    # -- Read settings --------------------------------------------------------
    try:
        settings, settings_file = read_settings_from_3mf(path)
    except zipfile.BadZipFile:
        print(f"{RED}Error: not a valid ZIP/3MF file.{RESET}")
        input("\nPress Enter to exit...")
        sys.exit(1)
    except Exception as exc:
        print(f"{RED}Error reading 3MF: {exc}{RESET}")
        input("\nPress Enter to exit...")
        sys.exit(1)

    if not settings:
        print(f"{YELLOW}No print settings found inside the 3MF archive.{RESET}")
        print("Expected one of:")
        for c in SETTINGS_CANDIDATES:
            print(f"  {c}")
        input("\nPress Enter to exit...")
        sys.exit(1)

    # -- Detect context -------------------------------------------------------
    nozzle_dia, nozzle_profile = detect_nozzle(settings)
    filament                   = detect_filament(settings)
    profile_name               = detect_profile_name(settings)

    banner("PRINT PROFILE SUMMARY")
    print(f"  Nozzle size    : {CYAN}{nozzle_dia}mm{RESET}")
    print(f"  Filament type  : {CYAN}{filament}{RESET}")
    print(f"  Profile name   : {CYAN}{profile_name}{RESET}")
    print(f"  Settings file  : {DIM}{settings_file or 'not found'}{RESET}")

    # -- Run checks -----------------------------------------------------------
    issues, good = run_checks(settings, nozzle_dia, nozzle_profile, filament)

    banner(f"ISSUES FOUND  ({len(issues)} total)")
    if issues:
        for i, iss in enumerate(issues, 1):
            print(f"  {RED}[{i:02d}] {iss['msg']}{RESET}")
            print(f"        Current    : {YELLOW}{iss['current']}{RESET}")
            print(f"        Recommended: {GREEN}{iss['recommended']}{RESET}")
    else:
        print(f"  {GREEN}No issues found — great settings!{RESET}")

    # -- Ask user: fix all? ---------------------------------------------------
    fix_all = False
    if issues:
        print()
        print(f"  {BOLD}Fix options:{RESET}")
        print(f"  {GREEN}[1]{RESET} Standard auto-fix  (safe defaults only)")
        print(f"  {YELLOW}[2]{RESET} Fix ALL issues     (fixes everything flagged above)")
        print(f"  {DIM}[3]{RESET} No fixes            (report only)")
        print()
        choice = input("  Choose [1/2/3]: ").strip()
        if choice == "2":
            fix_all = True
        elif choice == "3":
            banner("SUMMARY")
            print(f"  Issues found   : {RED}{len(issues)}{RESET}")
            print(f"  Auto-fixed     : {GREEN}0{RESET}  (skipped by user)")
            print(f"  Need attention : {YELLOW}{len(issues)}{RESET}")
            print()
            input("Press Enter to exit...")
            return

    # -- Apply fixes ----------------------------------------------------------
    fixed_settings = dict(settings)
    fixes = apply_fixes(fixed_settings, nozzle_dia, nozzle_profile, filament,
                        fix_all=fix_all)

    banner(f"AUTO-FIXES APPLIED  ({len(fixes)} total)")
    if fixes:
        for fx in fixes:
            print(f"  {GREEN}OK{RESET}  {fx['label']}")
            print(f"       Before: {YELLOW}{fx['before']}{RESET}"
                  f"  →  After: {GREEN}{fx['after']}{RESET}")

        saved_path = save_fixed_3mf(path, fixed_settings, settings_file)
        if saved_path:
            print(f"\n  {GREEN}Fixed file saved:{RESET}")
            print(f"  {DIM}{saved_path}{RESET}")
        else:
            print(f"\n  {RED}Could not save fixed file "
                  f"(settings location not found in archive).{RESET}")
    else:
        print(f"  {GREEN}Nothing to auto-fix — all fixable settings already OK!{RESET}")

    # -- Good settings --------------------------------------------------------
    banner(f"SETTINGS THAT LOOK GOOD  ({len(good)} total)")
    if good:
        for g in good:
            print(f"  {GREEN}OK{RESET}  {g}")
    else:
        print(f"  {DIM}(none detected — some settings may not be present in this file){RESET}")

    # -- Summary --------------------------------------------------------------
    banner("SUMMARY")
    remaining = max(0, len(issues) - len(fixes))
    print(f"  Issues found   : {RED if issues else GREEN}{len(issues)}{RESET}")
    print(f"  Auto-fixed     : {GREEN}{len(fixes)}{RESET}")
    print(f"  Need attention : {YELLOW if remaining else GREEN}{remaining}{RESET}"
          f"  {'(see issues list above)' if remaining else ''}")
    print()

    input("Press Enter to exit...")


if __name__ == "__main__":
    main()
