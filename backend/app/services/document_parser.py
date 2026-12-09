"""
Document parser service for extracting text from .txt, .pdf, and .docx files.

This service is standalone and does NOT import web frameworks (e.g. FastAPI).
It raises DocumentParseError on parsing failures or unsupported formats so that
calling layers (API routes, CLI tools, workers) can handle errors cleanly.
"""
from __future__ import annotations

import io
import os
import re
import zipfile
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Set

SUPPORTED_EXTENSIONS: Set[str] = {".txt", ".pdf", ".docx"}
MAX_DOCX_XML_BYTES = 20 * 1024 * 1024

_ZERO_WIDTH_RE = re.compile(r"[\u200b\u200c\u200d\ufeff\u2060\U000e0000-\U000e007f]")
_PDF_INVISIBLE_TR_RE = re.compile(rb"(?:^|\s)3\s+Tr(?:\s|$)")
_PDF_WHITE_RG_RE = re.compile(rb"(?:1(?:\.0+)?|0\.9[6-9]\d*)\s+(?:1(?:\.0+)?|0\.9[6-9]\d*)\s+(?:1(?:\.0+)?|0\.9[6-9]\d*)\s+rg\b")
_PDF_WHITE_G_RE = re.compile(rb"(?:1(?:\.0+)?|0\.9[6-9]\d*)\s+g\b")
_PDF_TINY_FONT_RE = re.compile(rb"/[A-Za-z0-9_.\-+]+\s+(\d+(?:\.\d+)?)\s+Tf\b")


class DocumentParseError(Exception):
    """Raised when document parsing fails or the format is unsupported/empty."""
    pass


def extract_text_from_txt(content: bytes) -> str:
    """Extract plain text from raw bytes attempting UTF-8 and Latin-1 fallbacks."""
    for encoding in ("utf-8", "utf-8-sig", "latin-1", "cp1252"):
        try:
            return content.decode(encoding)
        except (UnicodeDecodeError, ValueError):
            continue
    raise DocumentParseError("Unable to decode text file with standard encodings.")


def extract_text_from_pdf(content: bytes) -> str:
    """Extract text from PDF bytes using pypdf."""
    try:
        import pypdf
        reader = pypdf.PdfReader(io.BytesIO(content))
        pages_text = []
        for idx, page in enumerate(reader.pages):
            page_str = page.extract_text() or ""
            if page_str.strip():
                pages_text.append(page_str.strip())
        return "\n\n".join(pages_text)
    except Exception as e:
        raise DocumentParseError(f"Failed to extract text from PDF: {e}") from e


def extract_text_from_docx(content: bytes) -> str:
    """
    Extract text from DOCX bytes using pure Python standard library zipfile + XML.
    Parses word/document.xml without requiring heavy external dependencies.
    """
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as docx_zip:
            if "word/document.xml" not in docx_zip.namelist():
                raise DocumentParseError("Invalid DOCX file: missing word/document.xml")
            if docx_zip.getinfo("word/document.xml").file_size > MAX_DOCX_XML_BYTES:
                raise DocumentParseError("The uncompressed DOCX document exceeds the text extraction limit.")
            xml_content = docx_zip.read("word/document.xml")
        
        tree = ET.fromstring(xml_content)
        # Word XML namespaces
        ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
        
        paragraphs = []
        for p in tree.iterfind(".//w:p", ns):
            texts = [node.text for node in p.iterfind(".//w:t", ns) if node.text]
            p_text = "".join(texts).strip()
            if p_text:
                paragraphs.append(p_text)
                
        return "\n\n".join(paragraphs)
    except Exception as e:
        if isinstance(e, DocumentParseError):
            raise
        raise DocumentParseError(f"Failed to extract text from DOCX: {e}") from e


def parse_document(filename: str, content: bytes) -> str:
    """
    Unified entry point for document extraction.
    
    Supports: .txt, .pdf, .docx
    Returns extracted plain text string.
    Raises DocumentParseError if unsupported, corrupt, or empty.
    """
    if not filename:
        raise DocumentParseError("Filename cannot be empty.")
    
    _, ext = os.path.splitext(filename.lower())
    if ext not in SUPPORTED_EXTENSIONS:
        raise DocumentParseError(
            f"Unsupported file format '{ext or 'unknown'}'. Supported formats: .txt, .pdf, .docx"
        )
    
    if not content or len(content) == 0:
        raise DocumentParseError("File is empty (0 bytes).")
    
    if ext == ".txt":
        text = extract_text_from_txt(content)
    elif ext == ".pdf":
        text = extract_text_from_pdf(content)
    elif ext == ".docx":
        text = extract_text_from_docx(content)
    else:
        raise DocumentParseError(f"Unhandled extension '{ext}'")
    
    cleaned_text = text.strip()
    if not cleaned_text:
        raise DocumentParseError("Extracted document text is empty or unreadable.")
    
    return cleaned_text


def _is_near_white_hex(hex_color: str) -> bool:
    val = (hex_color or "").strip().lstrip("#").upper()
    if val == "WHITE":
        return True
    if len(val) == 6 and all(c in "0123456789ABCDEF" for c in val):
        r, g, b = int(val[0:2], 16), int(val[2:4], 16), int(val[4:6], 16)
        return r >= 245 and g >= 245 and b >= 245
    return False


def detect_hidden_text(filename: str, content: bytes, parsed_text: str = "") -> List[Dict[str, Any]]:
    """
    Inspect raw PDF/DOCX/TXT bytes and extracted text for stealth formatting tricks
    commonly used to hide prompt injections or keyword stuffing:
      - DOCX: w:vanish / w:webHidden runs, white/near-white w:color, tiny font w:sz <= 4 (<= 2pt)
      - PDF: invisible rendering mode (3 Tr), white fill color (1 1 1 rg / 1 g), tiny fonts (<= 2.5pt)
      - Text: zero-width characters or Unicode tag characters
    Returns structured review signals (non-scoring).
    """
    signals: List[Dict[str, Any]] = []
    _, ext = os.path.splitext((filename or "").lower())

    if parsed_text and _ZERO_WIDTH_RE.search(parsed_text):
        count = len(_ZERO_WIDTH_RE.findall(parsed_text))
        signals.append({
            "type": "hidden_unicode",
            "severity": "warning",
            "message": f"Detected {count} invisible zero-width or Unicode tag character(s) in resume text. Review source document.",
        })

    if not content:
        return signals

    if ext == ".docx":
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as docx_zip:
                if "word/document.xml" in docx_zip.namelist() and docx_zip.getinfo("word/document.xml").file_size <= MAX_DOCX_XML_BYTES:
                    tree = ET.fromstring(docx_zip.read("word/document.xml"))
                    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
                    vanished, white_runs, tiny_runs = [], [], []
                    for run in tree.iterfind(".//w:r", ns):
                        txt = "".join(t.text for t in run.iterfind(".//w:t", ns) if t.text).strip()
                        if not txt:
                            continue
                        rpr = run.find("w:rPr", ns)
                        if rpr is None:
                            continue
                        if rpr.find("w:vanish", ns) is not None or rpr.find("w:webHidden", ns) is not None:
                            vanished.append(txt[:80])
                        color_el = rpr.find("w:color", ns)
                        if color_el is not None:
                            cval = color_el.attrib.get(f"{{{ns['w']}}}val") or color_el.attrib.get("val", "")
                            if _is_near_white_hex(cval):
                                white_runs.append(txt[:80])
                        sz_el = rpr.find("w:sz", ns)
                        if sz_el is not None:
                            sz_val = sz_el.attrib.get(f"{{{ns['w']}}}val") or sz_el.attrib.get("val", "")
                            try:
                                if float(sz_val) <= 4.0:  # half-points: <= 2pt
                                    tiny_runs.append(txt[:80])
                            except ValueError:
                                pass
                    if vanished:
                        signals.append({
                            "type": "hidden_text",
                            "severity": "warning",
                            "message": f"DOCX contains {len(vanished)} hidden text run(s) marked as vanished/invisible.",
                            "sample": vanished[0],
                        })
                    if white_runs:
                        signals.append({
                            "type": "hidden_text",
                            "severity": "warning",
                            "message": f"DOCX contains {len(white_runs)} white/near-white colored text run(s).",
                            "sample": white_runs[0],
                        })
                    if tiny_runs:
                        signals.append({
                            "type": "hidden_text",
                            "severity": "warning",
                            "message": f"DOCX contains {len(tiny_runs)} micro-sized font run(s) (<= 2pt).",
                            "sample": tiny_runs[0],
                        })
        except Exception:
            pass

    elif ext == ".pdf":
        try:
            import pypdf
            reader = pypdf.PdfReader(io.BytesIO(content))
            invisible_tr = False
            white_fill = False
            tiny_font = False
            for page in reader.pages:
                raw_contents = page.get_contents()
                if raw_contents is None:
                    continue
                streams = list(raw_contents) if isinstance(raw_contents, list) else [raw_contents]
                for stream in streams:
                    try:
                        obj = stream.get_object() if hasattr(stream, "get_object") else stream
                        data = obj.get_data()
                    except Exception:
                        continue
                    if _PDF_INVISIBLE_TR_RE.search(data):
                        invisible_tr = True
                    if _PDF_WHITE_RG_RE.search(data) or _PDF_WHITE_G_RE.search(data):
                        white_fill = True
                    for m in _PDF_TINY_FONT_RE.finditer(data):
                        try:
                            if float(m.group(1)) <= 2.5:
                                tiny_font = True
                                break
                        except ValueError:
                            pass
            if invisible_tr:
                signals.append({
                    "type": "hidden_text",
                    "severity": "warning",
                    "message": "PDF uses invisible text rendering mode (Tr 3). Review source document for hidden text.",
                })
            if white_fill and tiny_font:
                signals.append({
                    "type": "hidden_text",
                    "severity": "warning",
                    "message": "PDF contains white-colored and micro-sized (<= 2.5pt) text streams. Review source document.",
                })
            elif tiny_font:
                signals.append({
                    "type": "hidden_text",
                    "severity": "warning",
                    "message": "PDF contains micro-sized font runs (<= 2.5pt). Review source document.",
                })
        except Exception:
            pass

    return signals
