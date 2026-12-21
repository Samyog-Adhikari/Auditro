# Runbook 02 — Windows Staff Laptop Installation

1. Run `AuditroSetup-0.3.0.exe` (installs per-user into `%LOCALAPPDATA%\Programs\Auditro`, no admin rights needed).
2. Optional for scanned PDFs/photos: install **Tesseract 5** with `eng` and `nep` traineddata and verify path in **Settings -> Check Tesseract**.
3. Sign in with your firm email/password; session tokens are stored in Windows Credential Manager (`keyring`).
