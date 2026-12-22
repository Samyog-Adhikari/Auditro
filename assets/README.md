# Auditro Assets

Place your custom brand logo here:
- `logo.png` (recommended 256x256 PNG with transparent background) or `logo.svg`
- Optional Windows app icon: `app.ico` (used by `auditro.spec` when present)

The desktop UI (`src/auditro/ui/widgets/logo_widget.py`) automatically loads `assets/logo.png` first, then `assets/logo.svg`, and falls back cleanly if missing.

The `icons/` folder contains the small set of navigation SVGs used by the desktop
workspace. They are from [Lucide](https://lucide.dev/icons), use a consistent
line style, and are shipped locally so the UI does not need a network connection
to render icons. Lucide icons are distributed under the ISC License; see
[Lucide's license](https://lucide.dev/license/).
