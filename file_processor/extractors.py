import io
import logging
import zipfile
from typing import List, Optional
from defusedxml import ElementTree as ET  # Safe XML parsing

import openpyxl
import pdfplumber
from charset_normalizer import from_bytes
from fastapi import HTTPException

logging.getLogger("pdfminer").setLevel(logging.ERROR)
logger = logging.getLogger(__name__)

# Remove hard truncation limit - scan in chunks or fail closed
# MAX_EXTRACTED_CHARS = 500_000  # REMOVED

# Safety limits for extraction
MAX_UNCOMPRESSED_SIZE = 50_000_000  # 50 MB max uncompressed
MAX_COMPRESSION_RATIO = 100  # Max 100:1 compression ratio
MAX_PDF_PAGES = 100  # Max pages to process
MAX_XLSX_ROWS = 10_000  # Max rows per sheet
MAX_XLSX_CELLS = 50_000  # Max cells per sheet

# Legacy OLE2 compound-file signature used by .doc, .xls and encrypted
# Office documents.  These are NOT ZIP packages, so they can never be read
# by python-docx / openpyxl.
_OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"

# Relationship type suffixes for the main document part.  Word can emit the
# transitional ("schemas.openxmlformats.org") or Strict ("purl.oclc.org")
# variant; we accept both.
_MAIN_DOC_REL_SUFFIXES = ("/officeDocument",)

# Also include headers, footers, footnotes, endnotes, comments
_WORD_REL_SUFFIXES = (
    "/officeDocument",
    "/header",
    "/footer",
    "/footnotes",
    "/endnotes",
    "/comments",
)


def _localname(tag: str) -> str:
    """Return an XML tag name without its namespace."""
    return tag.rsplit("}", 1)[-1]


def _looks_like_ole2(file_content: bytes) -> bool:
    return file_content.startswith(_OLE2_MAGIC)


def _looks_like_rtf(file_content: bytes) -> bool:
    return file_content.lstrip()[:5] == b"{\\rtf"


def _looks_like_html(file_content: bytes) -> bool:
    head = file_content.lstrip()[:200].lower()
    return head.startswith(b"<!doctype html") or head.startswith(b"<html")


def _legacy_office_error(extension: str) -> HTTPException:
    ext = extension or ".doc"
    return HTTPException(
        status_code=400,
        detail=(
            f"This is not a modern {ext} file. It is an older/legacy Office "
            "file (or a password-protected document). Open it in Microsoft "
            f"Word, remove any password, then use File > Save As and choose "
            f"{ext} (Word Document) before uploading it again."
        ),
    )


def _find_main_document_part(zf: zipfile.ZipFile, names: List[str]) -> Optional[str]:
    """Locate the main Word document XML part inside a DOCX package."""
    if "word/document.xml" in names:
        return "word/document.xml"

    # Follow the package relationships (handles Strict OOXML and custom paths).
    if "_rels/.rels" in names:
        try:
            root = ET.fromstring(zf.read("_rels/.rels"))
            for rel in root:
                rel_type = rel.get("Type", "")
                if rel_type.endswith(_MAIN_DOC_REL_SUFFIXES):
                    target = (rel.get("Target") or "").lstrip("/")
                    if target and target in names:
                        return target
        except ET.ParseError:
            logger.warning("Could not parse _rels/.rels in DOCX package")

    # Last resort: any plausible Word document XML part.
    for name in names:
        lowered = name.lower()
        if (
            lowered.startswith("word/")
            and lowered.endswith(".xml")
            and "document" in lowered
        ):
            return name
    return None


def _find_all_word_parts(zf: zipfile.ZipFile, names: List[str]) -> List[str]:
    """Find all Word parts (document, headers, footers, footnotes, endnotes, comments)."""
    parts = []
    
    # Main document
    main_part = _find_main_document_part(zf, names)
    if main_part:
        parts.append(main_part)
    
    # Find all related parts via relationships
    if "_rels/.rels" in names:
        try:
            root = ET.fromstring(zf.read("_rels/.rels"))
            for rel in root:
                rel_type = rel.get("Type", "")
                if rel_type.endswith(_WORD_REL_SUFFIXES):
                    target = (rel.get("Target") or "").lstrip("/")
                    if target and target in names and target not in parts:
                        parts.append(target)
        except ET.ParseError:
            logger.warning("Could not parse _rels/.rels in DOCX package")
    
    # Also check for header/footer/footnote/endnote/comment parts directly
    for name in names:
        lowered = name.lower()
        if (
            lowered.startswith("word/")
            and lowered.endswith(".xml")
            and any(keyword in lowered for keyword in ["header", "footer", "footnote", "endnote", "comment"])
            and name not in parts
        ):
            parts.append(name)
    
    return parts


def _docx_xml_to_text(xml_bytes: bytes) -> str:
    """Extract readable text from a WordprocessingML document part.

    This is intentionally namespace-agnostic so it works for both
    Transitional and Strict Open XML documents, and does not depend on the
    package relationship metadata that python-docx is strict about.
    """
    root = ET.fromstring(xml_bytes)
    chunks: List[str] = []

    def walk(node: ET.Element) -> None:
        name = _localname(node.tag)
        if name == "t":
            if node.text:
                chunks.append(node.text)
        elif name == "tab":
            chunks.append("\t")
        elif name in {"br", "cr"}:
            chunks.append("\n")
        for child in node:
            walk(child)
        if name == "p":
            chunks.append("\n")
        elif name in {"tc", "tr"}:
            chunks.append(" ")

    walk(root)
    text = "".join(chunks)
    # Collapse the runs of blank lines produced by paragraph boundaries while
    # keeping intentional single line breaks.
    lines = [line.strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def _extract_docx_text(file_content: bytes, filename: str) -> str:
    extension = (filename.rsplit(".", 1)[-1] if "." in filename else "docx")
    display_ext = f".{extension.lower()}"

    if _looks_like_ole2(file_content):
        raise _legacy_office_error(display_ext)
    if _looks_like_rtf(file_content):
        raise HTTPException(
            status_code=400,
            detail=(
                "This file is actually an RTF document with a Word extension. "
                "Open it in Word and use File > Save As > Word Document "
                "(*.docx), then upload it again."
            ),
        )
    if _looks_like_html(file_content):
        raise HTTPException(
            status_code=400,
            detail=(
                "This file is actually an HTML/web page with a Word extension. "
                "Open it in Word and use File > Save As > Word Document "
                "(*.docx), then upload it again."
            ),
        )

    try:
        with zipfile.ZipFile(io.BytesIO(file_content)) as zf:
            # ZIP safety: check compression ratio and uncompressed size
            total_uncompressed = 0
            for info in zf.infolist():
                total_uncompressed += info.file_size
                if info.file_size > 0 and info.compress_size > 0:
                    ratio = info.file_size / info.compress_size
                    if ratio > MAX_COMPRESSION_RATIO:
                        raise HTTPException(
                            status_code=400,
                            detail=f"Compression ratio {ratio:.1f}:1 exceeds maximum {MAX_COMPRESSION_RATIO}:1"
                        )
            if total_uncompressed > MAX_UNCOMPRESSED_SIZE:
                raise HTTPException(
                    status_code=400,
                    detail=f"Uncompressed size {total_uncompressed} bytes exceeds maximum {MAX_UNCOMPRESSED_SIZE}"
                )
            
            names = zf.namelist()
            parts = _find_all_word_parts(zf, names)
            if not parts:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        "This .docx file is damaged or is not a real Word "
                        "document (no document body was found). Open it in "
                        "Word and re-save it with File > Save As > Word "
                        "Document (*.docx)."
                    ),
                )
            
            all_text = []
            for part in parts:
                try:
                    xml_bytes = zf.read(part)
                    text = _docx_xml_to_text(xml_bytes)
                    if text.strip():
                        all_text.append(text)
                except ET.ParseError:
                    logger.warning(f"Could not parse DOCX part: {part}")
                    continue
            
            return "\n\n".join(all_text)
    except zipfile.BadZipFile as exc:
        logger.warning("DOCX is not a valid ZIP package: %s", exc)
        raise HTTPException(
            status_code=400,
            detail=(
                "This file is not a valid .docx document. It may be "
                "corrupted, or it may be an older Word file that was renamed. "
                "Open it in Word and re-save it with File > Save As > Word "
                "Document (*.docx)."
            ),
        ) from exc
    except ET.ParseError as exc:
        logger.warning("DOCX document XML could not be parsed: %s", exc)
        raise HTTPException(
            status_code=400,
            detail=(
                "The Word document body is corrupted and could not be read. "
                "Open it in Word, re-save it with File > Save As > Word "
                "Document (*.docx), then upload it again."
            ),
        ) from exc


def _extract_xlsx_text(file_content: bytes) -> str:
    def _load_and_extract(data_only: bool) -> str:
        workbook = openpyxl.load_workbook(io.BytesIO(file_content), data_only=data_only)
        text_parts: List[str] = []
        
        # Include all sheets, including hidden ones
        for sheet in workbook.worksheets:
            # Check if sheet is hidden (0=visible, 1=hidden, 2=very hidden)
            # We still extract from hidden sheets for security scanning
            row_count = 0
            cell_count = 0
            for row in sheet.iter_rows(values_only=False):  # Need cell objects for comments
                row_count += 1
                if row_count > MAX_XLSX_ROWS:
                    logger.warning(f"Sheet '{sheet.title}' exceeds max rows ({MAX_XLSX_ROWS}), stopping early")
                    break
                row_texts = []
                for cell in row:
                    cell_count += 1
                    if cell_count > MAX_XLSX_CELLS:
                        logger.warning(f"Sheet '{sheet.title}' exceeds max cells ({MAX_XLSX_CELLS}), stopping early")
                        break
                    if cell.value is not None:
                        row_texts.append(str(cell.value))
                    # Also extract cell comments
                    if cell.comment:
                        row_texts.append(f"[COMMENT: {cell.comment.text}]")
                if row_texts:
                    text_parts.append(" ".join(row_texts))
        return "\n".join(text_parts)

    try:
        # First try with data_only=True to get cached formula results.
        extracted = _load_and_extract(data_only=True)
        # If data_only yields nothing useful, formulas had no cached values;
        # fall back to reading the formula text itself.
        if not extracted.strip():
            extracted = _load_and_extract(data_only=False)
        return extracted
    except Exception as exc:  # noqa: BLE001 - openpyxl raises many types
        logger.warning("XLSX could not be opened: %s", exc)
        raise HTTPException(
            status_code=400,
            detail=(
                "This file could not be read as an Excel workbook. It may be "
                "corrupted or password-protected. Open it in Excel, remove any "
                "password, and save it as .xlsx before uploading again."
            ),
        ) from exc


def _extract_pdf_text(file_content: bytes) -> str:
    try:
        text_parts: List[str] = []
        unreadable_pages = 0
        with pdfplumber.open(io.BytesIO(file_content)) as pdf:
            for i, page in enumerate(pdf.pages):
                if i >= MAX_PDF_PAGES:
                    logger.warning(f"PDF exceeds max pages ({MAX_PDF_PAGES}), stopping early")
                    text_parts.append(f"\n[WARNING: PDF has more than {MAX_PDF_PAGES} pages, only first {MAX_PDF_PAGES} processed]")
                    break
                page_text = page.extract_text()
                if page_text:
                    text_parts.append(page_text)
                else:
                    unreadable_pages += 1
                    logger.warning(f"PDF page {i+1} has no extractable text (may be scanned/image-only)")
        
        if unreadable_pages > 0:
            text_parts.append(f"\n[WARNING: {unreadable_pages} page(s) had no extractable text - may be scanned or image-only]")
        
        return "\n".join(text_parts)
    except Exception as exc:  # noqa: BLE001 - pdfplumber raises many types
        logger.warning("PDF could not be read: %s", exc)
        raise HTTPException(
            status_code=400,
            detail=(
                "This PDF could not be read. It may be corrupted or "
                "password-protected. Re-save the PDF without a password, or "
                "export it again, then upload it."
            ),
        ) from exc


class FileExtractor:
    @staticmethod
    def extract_text(
        file_content: bytes, mime_type: str, filename: str = "upload"
    ) -> str:
        try:
            # Text-based files: detect encoding with charset-normalizer
            if mime_type in {
                "text/plain", "application/json", "text/csv",
                "text/x-python", "text/x-javascript", "text/x-typescript",
                "text/x-java", "text/x-c", "text/x-cpp", "text/x-go",
                "text/x-rust", "text/x-ruby", "text/x-php", "text/x-sql",
                "text/markdown", "text/x-log", "application/x-yaml",
            } or mime_type.startswith("text/"):
                result = from_bytes(file_content)
                best = result.best()
                if best is None:
                    raise HTTPException(
                        status_code=400,
                        detail="Could not detect text encoding. File may be binary or corrupted."
                    )
                text = str(best)
            
            elif mime_type == "application/pdf":
                text = _extract_pdf_text(file_content)

            elif mime_type == (
                "application/vnd.openxmlformats-officedocument."
                "wordprocessingml.document"
            ):
                text = _extract_docx_text(file_content, filename)

            elif mime_type == (
                "application/vnd.openxmlformats-officedocument."
                "spreadsheetml.sheet"
            ):
                text = _extract_xlsx_text(file_content)

            else:
                raise HTTPException(
                    status_code=415,
                    detail=f"Files of type {mime_type} are not supported.",
                )

        except HTTPException:
            raise
        except Exception as exc:  # noqa: BLE001 - final safety net
            logger.exception("Unexpected failure while extracting file content")
            raise HTTPException(
                status_code=400,
                detail=(
                    "The file could not be read. It may be corrupted or "
                    "password-protected. Try opening it in its original "
                    "application, re-saving it, and uploading it again."
                ),
            ) from exc

        # No truncation - scan full content or fail closed for extremely large files
        # This prevents bypasses where secrets are placed after the truncation point
        # If file is extremely large (>10MB text), reject it
        MAX_TEXT_SIZE = 10_000_000  # 10MB
        if len(text) > MAX_TEXT_SIZE:
            raise HTTPException(
                status_code=413,
                detail=(
                    f"Extracted text exceeds maximum allowed size ({MAX_TEXT_SIZE} chars). "
                    "File is too large to scan safely."
                ),
            )

        return text
