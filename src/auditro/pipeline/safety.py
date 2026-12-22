"""File safety checks: magic bytes, macro/xlsm rejection, zip/pixel bombs, Defender CLI."""
from __future__ import annotations

import shutil
import subprocess  # nosec B404
import sys
import zipfile
from pathlib import Path

from PIL import Image

from auditro.core.exceptions import GateError

DEFAULT_MAX_FILE_BYTES = 25 * 1024 * 1024
MAX_ZIP_UNCOMPRESSED_BYTES = 100 * 1024 * 1024
MAX_ZIP_ENTRIES = 5000
MAX_IMAGE_PIXELS = 50_000_000

_ALLOWED_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".xlsx",
        ".pdf",
        ".png",
        ".jpg",
        ".jpeg",
        ".tiff",
        ".tif",
        ".bmp",
        ".webp",
        ".heic",
        ".docx",
    }
)


def _check_magic_bytes(path: Path, ext: str) -> None:
    head = path.read_bytes()[:16]
    if ext == ".pdf":
        if not head.startswith(b"%PDF-"):
            raise GateError(
                "File extension is .pdf but magic bytes do not match PDF.",
                code="SEC-002",
            )
    elif ext in {".xlsx", ".docx"}:
        if not head.startswith(b"PK\x03\x04"):
            raise GateError(
                f"File extension is {ext} but magic bytes do not match ZIP/OOXML.",
                code="SEC-002",
            )
    elif ext == ".png":
        if not head.startswith(b"\x89PNG\r\n\x1a\n"):
            raise GateError(
                "File extension is .png but magic bytes do not match PNG.",
                code="SEC-002",
            )
    elif ext in {".jpg", ".jpeg"}:
        if not head.startswith(b"\xff\xd8\xff"):
            raise GateError(
                f"File extension is {ext} but magic bytes do not match JPEG.",
                code="SEC-002",
            )
    elif ext in {".tif", ".tiff"}:
        if not (head.startswith(b"II*\x00") or head.startswith(b"MM\x00*")):
            raise GateError(
                f"File extension is {ext} but magic bytes do not match TIFF.",
                code="SEC-002",
            )
    elif ext == ".bmp" and not head.startswith(b"BM"):
        raise GateError("File extension is .bmp but magic bytes do not match BMP.", code="SEC-002")
    elif ext == ".webp" and not (head.startswith(b"RIFF") and head[8:12] == b"WEBP"):
        raise GateError(
            "File extension is .webp but magic bytes do not match WebP.", code="SEC-002"
        )
    elif ext == ".heic" and not (
        head[4:8] == b"ftyp" and head[8:12] in {b"heic", b"heix", b"hevc", b"mif1"}
    ):
        raise GateError(
            "File extension is .heic but magic bytes do not match HEIC.", code="SEC-002"
        )


def _check_ooxml_zip(path: Path) -> None:
    try:
        with zipfile.ZipFile(path, "r") as zf:
            infos = zf.infolist()
            if len(infos) > MAX_ZIP_ENTRIES:
                raise GateError("Archive exceeds maximum allowed zip entries.", code="SEC-003")
            total_uncompressed = 0
            for info in infos:
                lower_name = info.filename.casefold()
                if "vbaproject.bin" in lower_name or lower_name.endswith(".bin"):
                    raise GateError(
                        "Macro-enabled binary (vbaProject.bin) is not allowed.",
                        code="SEC-001",
                    )
                total_uncompressed += info.file_size
                if total_uncompressed > MAX_ZIP_UNCOMPRESSED_BYTES:
                    raise GateError(
                        "Archive uncompressed size exceeds safety limit (zip bomb guard).",
                        code="SEC-003",
                    )
    except zipfile.BadZipFile as exc:
        raise GateError(f"Corrupted OOXML archive: {exc}", code="SEC-002") from exc


def _check_image_pixels(path: Path) -> None:
    Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
    try:
        if path.suffix.casefold() == ".heic":
            try:
                import pillow_heif  # type: ignore[import-not-found]
            except ImportError as exc:
                raise GateError(
                    "HEIC decoding is not installed in this build. Save the photo as JPEG or PNG.",
                    code="HEIC_DECODER_MISSING",
                ) from exc
            pillow_heif.register_heif_opener()
        with Image.open(path) as img:
            w, h = img.size
            if w * h > MAX_IMAGE_PIXELS:
                raise GateError(
                    "Image resolution exceeds maximum pixel safety limit.",
                    code="SEC-003",
                )
    except Image.DecompressionBombError as exc:
        raise GateError("Image decompression bomb detected.", code="SEC-003") from exc
    except OSError as exc:
        raise GateError(f"Invalid or unreadable image file: {exc}", code="SEC-002") from exc


def run_defender_scan(path: Path) -> bool:
    """Optionally run Windows Defender CLI scan if available; returns True if clean/skipped."""
    if sys.platform != "win32":
        return True
    mp_cmd = shutil.which("MpCmdRun.exe")
    if not mp_cmd:
        default_mp = Path(r"C:\Program Files\Windows Defender\MpCmdRun.exe")
        if not default_mp.is_file():
            return True
        mp_cmd = str(default_mp)
    proc = subprocess.run(  # nosec B603
        [mp_cmd, "-Scan", "-ScanType", "3", "-File", str(path)],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if proc.returncode != 0:
        raise GateError("Windows Defender scan flagged the file.", code="SEC-004")
    return True


def validate_file_safety(
    path: Path,
    *,
    max_bytes: int = DEFAULT_MAX_FILE_BYTES,
    scan_defender: bool = False,
) -> None:
    """Validate file existence, extension, size, magic bytes, and bomb/macro guards."""
    if not path.is_file():
        raise GateError(f"File not found: {path}", code="FILE_NOT_FOUND")
    ext = path.suffix.casefold()
    if ext == ".xlsm":
        raise GateError("Macro-enabled .xlsm files are blocked by policy.", code="SEC-001")
    if ext not in _ALLOWED_EXTENSIONS:
        raise GateError(f"Unsupported file extension {ext!r}.", code="SEC-001")

    size = path.stat().st_size
    if size <= 0:
        raise GateError("File is empty.", code="SEC-002")
    if size > max_bytes:
        raise GateError(
            f"File size ({size} bytes) exceeds {max_bytes} byte limit.",
            code="SEC-003",
        )

    _check_magic_bytes(path, ext)
    if ext in {".xlsx", ".docx"}:
        _check_ooxml_zip(path)
    elif ext in {".png", ".jpg", ".jpeg", ".tiff", ".tif", ".bmp", ".webp", ".heic"}:
        _check_image_pixels(path)

    if scan_defender:
        run_defender_scan(path)
