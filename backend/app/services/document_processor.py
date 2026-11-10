"""Document processing — PDF, DOCX, TXT, Markdown.

Extracts text, then uses structured extraction to merge relevant
information into the existing project state.  Each claim is
associated with its source document.
"""

from __future__ import annotations

import io
import logging
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


def extract_text(filename: str, content: bytes) -> str:
    """Extract plain text from uploaded file bytes."""
    ext = Path(filename).suffix.lower()

    if ext == ".pdf":
        return _extract_pdf(content)
    elif ext in {".docx", ".doc"}:
        return _extract_docx(content)
    elif ext in {".txt", ".md", ".markdown"}:
        return content.decode("utf-8", errors="replace")
    else:
        # Try UTF-8 decode as fallback
        try:
            return content.decode("utf-8", errors="replace")
        except Exception:
            return ""


def _extract_pdf(content: bytes) -> str:
    try:
        import fitz  # PyMuPDF

        doc = fitz.open(stream=content, filetype="pdf")
        pages = []
        for page in doc:
            pages.append(page.get_text())
        return "\n\n".join(pages)
    except ImportError:
        logger.warning("PyMuPDF not installed — PDF extraction unavailable.")
        return ""
    except Exception as exc:
        logger.error("PDF extraction failed: %s", exc)
        return ""


def _extract_docx(content: bytes) -> str:
    try:
        from docx import Document

        doc = Document(io.BytesIO(content))
        paragraphs = [p.text for p in doc.paragraphs if p.text.strip()]
        return "\n\n".join(paragraphs)
    except ImportError:
        logger.warning("python-docx not installed — DOCX extraction unavailable.")
        return ""
    except Exception as exc:
        logger.error("DOCX extraction failed: %s", exc)
        return ""


async def extract_from_document(
    filename: str,
    text: str,
    existing_project_data: dict,
) -> dict:
    """Use LLM to extract project fields from document text.

    Returns {field: value} updates.  Marks source as the document filename.
    """
    from app.services.extraction import FIELD_SCHEMA
    from app.services.llm_client import structured_extraction

    if not text.strip():
        return {}

    # Truncate very large documents
    truncated = text[:8000]
    if len(text) > 8000:
        truncated += "\n\n[Document truncated for extraction]"

    existing_summary = {
        k: v
        for k, v in existing_project_data.items()
        if not k.startswith("_") and v is not None
    }

    prompt = f"""Document: {filename}

Document content:
{truncated}

Already collected project information:
{existing_summary}

Extract any project information from the document that is not already captured.
Do not duplicate information already collected.
Only extract information clearly stated in the document."""

    result = await structured_extraction(prompt, FIELD_SCHEMA)
    return result


def detect_seo_audit(filename: str, text: str) -> bool:
    """Heuristic: return True if the document looks like a Screaming Frog audit."""
    lower = filename.lower() + text[:500].lower()
    signals = ["screaming frog", "crawl report", "seo audit", "status code", "response code"]
    return any(s in lower for s in signals)


def extract_seo_audit_issues(text: str) -> dict:
    """Parse key issues from a Screaming Frog export (CSV-like text).

    Returns:
        {
            "site_wide": [...],
            "recommendations": [...],
            "raw_excerpt": str,
        }
    """
    # Basic extraction: look for lines containing common issue patterns
    lines = text.splitlines()
    issues = []
    for line in lines[:200]:  # Scan first 200 lines
        lower = line.lower()
        if any(
            keyword in lower
            for keyword in [
                "missing", "duplicate", "redirect", "broken", "slow",
                "no title", "no description", "canonical", "noindex",
            ]
        ):
            issues.append(line.strip())

    return {
        "site_wide": issues[:20],
        "recommendations": [],
        "raw_excerpt": text[:1000],
    }
