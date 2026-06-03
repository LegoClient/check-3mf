# [OUTDATED] check-3mf
ONLY CHECKS PLA BASIC AND TRANSLUSSION

A Python script that checks **Bambu Lab `.3mf` print settings files** for common mistakes, flags issues with clear before/after values, and optionally auto-fixes them — saving a corrected `_fixed.3mf` alongside the original.

Designed for the **Bambu Lab P2S** (and compatible printers) with nozzle-aware thresholds for 0.2 mm and 0.4 mm nozzles.

---

## Features

### Checks
| Setting | Condition flagged |
|---|---|
| Layer height vs nozzle | > 75% of nozzle diameter |
| Initial layer speed | > 50 mm/s |
| Seam position | not `aligned` or `back` |
| Elephant foot compensation | set to 0 |
| Top shell layers | < 5 |
| Bottom shell layers | < 4 |
| Top surface pattern | not `monotonic` / `monotonicline` |
| Outer wall speed | over nozzle limit |
| Inner wall speed | > 200 mm/s |
| Bridge speed | > 50 mm/s |
| Spiral vase mode | accidentally left on |
| Prime tower | on for single-colour prints |
| Nozzle temperature | outside range for PLA / PETG / TPU |
| TPU outer wall speed | > 40 mm/s |
| Brim | none set (adhesion warning) |

### Auto-fixes (saved as `filename_fixed.3mf`)
| Setting | Fixed value |
|---|---|
| Nozzle temp (PLA) | 210 °C |
| Nozzle temp (PETG) | 240 °C |
| Infill pattern | gyroid |
| Infill density | 25 % (if below 25 %) |
| Wall loops | 4 (if below 4) |
| Top surface speed | nozzle-specific limit |
| Prime tower | OFF |
| Initial layer height | 0.2 mm (if below 0.15 mm) |
| Brim width | 8 mm (if below 5 mm) |
| Outer wall speed | nozzle-specific limit |
| Bridge speed | 50 mm/s (if over 50 mm/s) |
| Elephant foot comp. | 0.15 mm (if 0) |

**Fix-all mode** additionally fixes: layer height, initial layer speed, seam position, top/bottom shell counts, top surface pattern, inner wall speed.

### Nozzle-aware thresholds
| | 0.2 mm nozzle | 0.4 mm nozzle |
|---|---|---|
| Max outer wall speed | 80 mm/s | 100 mm/s |
| Max top surface speed | 60 mm/s | 80 mm/s |
| Max PLA temp | 215 °C | 220 °C |
| Max PETG temp | not recommended | 245 °C |
| Max layer height | 0.18 mm | 0.30 mm |

---

## Requirements

- Python 3.10 or newer
- No third-party packages — standard library only (`zipfile`, `json`, `sys`, `os`)

---

## Usage

### Drag and drop (easiest)

1. Open `C:\...\check-3mf\` in Windows Explorer alongside the folder containing your `.3mf` file.
2. Drag the `.3mf` file and drop it onto `check_3mf.py` (or `Check 3MF.bat` on your Desktop).
3. A terminal window opens, shows the report, and asks which fix mode to use.

> **Note:** Running `python check_3mf.py` with no file just shows the usage message. You must always give it a file.

### Terminal

```cmd
cd C:\...\check-3mf
python check_3mf.py "C:\path\to\your_file.3mf"
```

Tip: after typing `python check_3mf.py `, drag your `.3mf` file into the terminal to paste its path automatically.

### Fix modes

After the issues list, the script asks:

```
[1] Standard auto-fix  (safe defaults only)
[2] Fix ALL issues     (fixes everything flagged above)
[3] No fixes           (report only)
```

The fixed file is always saved as `yourfile_fixed.3mf` in the same folder as the original.

---

## Windows Desktop Shortcut

Copy `Check 3MF.bat` to your Desktop.

- **Drag a `.3mf` onto it** → runs immediately
- **Double-click it** → prompts you to paste or drag a file path

---

## Output example

```
==============================================================
  Bambu Lab 3MF Checker & Auto-Fixer
==============================================================
  File: my_print.3mf

  Nozzle size    : 0.4mm
  Filament type  : PLA
  Profile name   : Quality 0.20mm @BBL P2S

ISSUES FOUND  (3 total)
  [01] Layer height > 75% of nozzle diameter
        Current    : 0.32mm (80% of nozzle)
        Recommended: <= 0.30mm
  [02] Elephant foot compensation is 0
        Current    : 0mm
        Recommended: 0.15mm recommended
  [03] Outer wall speed too high for 0.4mm nozzle
        Current    : 120.0mm/s
        Recommended: <= 100mm/s

AUTO-FIXES APPLIED  (2 total)
  OK  Elephant foot compensation 0 → 0.15mm
  OK  Outer wall speed 120 → 100mm/s

  Fixed file saved: my_print_fixed.3mf

SUMMARY
  Issues found   : 3
  Auto-fixed     : 2
  Need attention : 1
```

---

## File structure

```
check-3mf/
├── check_3mf.py      # main script
├── Check 3MF.bat     # Windows drag-and-drop launcher
├── HOW_TO_USE.txt    # full usage guide
├── README.md
└── LICENSE
```

---

## License

MIT — see [LICENSE](LICENSE).
