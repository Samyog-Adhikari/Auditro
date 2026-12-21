# Auditro Assets

Place your custom brand logo here:
- `logo.png` (recommended 256x256 PNG with transparent background) or `logo.svg`
- Optional Windows app icon: `app.ico` (used by `auditro.spec` when present)

The desktop UI (`src/auditro/ui/widgets/logo_widget.py`) automatically loads `assets/logo.png` first, then `assets/logo.svg`, and falls back cleanly if missing.
