"""Tests for document processing."""

import pytest
from app.services.document_processor import (
    extract_text,
    detect_seo_audit,
    extract_seo_audit_issues,
)


def test_extract_text_from_txt():
    content = b"This is a test document about Jaarvis Technologies."
    result = extract_text("document.txt", content)
    assert "Jaarvis Technologies" in result


def test_extract_text_from_md():
    content = b"# Case Study\n\nThis is a markdown document."
    result = extract_text("notes.md", content)
    assert "Case Study" in result


def test_extract_text_unsupported_fallback():
    content = b"plain text fallback"
    result = extract_text("file.xyz", content)
    assert "plain text fallback" in result


def test_detect_seo_audit_screaming_frog():
    text = "screaming frog export\nStatus Code,URL,Title\n200,https://example.com,Home"
    assert detect_seo_audit("crawl_report.csv", text) is True


def test_detect_seo_audit_false_for_regular_doc():
    text = "This is a project brief for the client."
    assert detect_seo_audit("project_brief.pdf", text) is False


def test_extract_seo_audit_issues_finds_missing():
    text = "URL,Status\nhttps://example.com/page,Missing title\nhttps://example.com/other,Broken link"
    result = extract_seo_audit_issues(text)
    assert "site_wide" in result
    assert len(result["site_wide"]) >= 1


def test_extract_seo_audit_issues_has_raw_excerpt():
    text = "some content"
    result = extract_seo_audit_issues(text)
    assert "raw_excerpt" in result
