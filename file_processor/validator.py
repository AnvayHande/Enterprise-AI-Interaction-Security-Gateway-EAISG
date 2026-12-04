import os

from fastapi import HTTPException

try:
    import magic
except Exception:  # pragma: no cover - libmagic is platform dependent
    magic = None

MAX_FILE_SIZE_BYTES = 20 * 1024 * 1024

ALLOWED_MIME_TYPES = {
    "text/plain": [".txt", ".csv"],
    "application/pdf": [".pdf"],
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": [
        ".docx"
    ],
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": [".xlsx"],
    "application/json": [".json"],
}


# MIME types that python-magic-bin on Windows cannot reliably detect
# (Office Open XML files are ZIP-based and show as application/octet-stream).
# Map file extensions to their proper MIME types as a fallback.
_EXTENSION_TO_MIME = {
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}

# Generic MIME types that magic may return for ZIP-based Office files.
_GENERIC_MIME_TYPES = {"application/octet-stream", "application/zip"}

# Legacy binary Office formats. These are OLE2 compound files, not ZIP
# packages, and cannot be parsed by the modern extractors.
_LEGACY_OFFICE_MIME_TYPES = {
    "application/msword",
    "application/vnd.ms-excel",
    "application/vnd.ms-powerpoint",
}

_OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"

_LEGACY_OFFICE_MESSAGE = (
    "This is an older Office file format (.doc/.xls) or a password-protected "
    "document, which is not supported. Open it in Microsoft Office, remove "
    "any password, then use File > Save As and choose .docx (Word) or .xlsx "
    "(Excel) before uploading it again."
)


def _is_legacy_office_content(file_content: bytes, extension: str) -> bool:
    if file_content.startswith(_OLE2_MAGIC):
        return True
    return extension in {".doc", ".xls", ".ppt"}


class FileValidator:
    @staticmethod
    def validate_size(file_content: bytes) -> None:
        if not file_content:
            raise HTTPException(status_code=400, detail="File is empty")
        if len(file_content) > MAX_FILE_SIZE_BYTES:
            max_mb = MAX_FILE_SIZE_BYTES // (1024 * 1024)
            raise HTTPException(
                status_code=413,
                detail=(
                    f"This file is larger than the {max_mb} MB upload limit. "
                    "Compress it or split it into smaller files, then try again."
                ),
            )

    @staticmethod
    def validate_type(file_content: bytes, filename: str) -> str:
        if magic is None:
            raise HTTPException(
                status_code=503,
                detail="File type detection is unavailable on this server.",
            )

        try:
            inferred_mime = magic.from_buffer(file_content, mime=True)
        except Exception as exc:
            raise HTTPException(
                status_code=415, detail="Could not determine file type"
            ) from exc

        safe_name = os.path.basename(filename or "")
        _, extension = os.path.splitext(safe_name)
        extension = extension.lower()

        # Legacy binary Office files and encrypted documents cannot be parsed
        # by the modern extractors. Give the user an actionable message rather
        # than a generic "unsupported type" error.
        if _is_legacy_office_content(
            file_content, extension
        ) or inferred_mime in _LEGACY_OFFICE_MIME_TYPES:
            raise HTTPException(
                status_code=400, detail=_LEGACY_OFFICE_MESSAGE
            )

        # python-magic-bin on Windows cannot reliably detect Office Open XML
        # files (DOCX/XLSX) — they are ZIP-based and show as
        # application/octet-stream. Fall back to extension-based detection.
        if inferred_mime in _GENERIC_MIME_TYPES:
            if extension in _EXTENSION_TO_MIME:
                inferred_mime = _EXTENSION_TO_MIME[extension]

        # libmagic commonly reports JSON as text/plain. Honour the .json
        # extension so it is not rejected as an extension/content mismatch.
        if inferred_mime == "text/plain" and extension == ".json":
            inferred_mime = "application/json"

        if inferred_mime not in ALLOWED_MIME_TYPES:
            raise HTTPException(
                status_code=415,
                detail=(
                    f"Unsupported file type ({inferred_mime}). Supported "
                    "files are PDF, Word (.docx), Excel (.xlsx), TXT, CSV "
                    "and JSON."
                ),
            )

        if extension not in ALLOWED_MIME_TYPES[inferred_mime]:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"The file extension ({extension or 'none'}) does not "
                    f"match its actual content type ({inferred_mime}). Rename "
                    "the file with the correct extension or re-save it in the "
                    "matching format, then try again."
                ),
            )

        return inferred_mime
