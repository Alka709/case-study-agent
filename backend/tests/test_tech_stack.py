"""Synchronous tests for technology stack normalisation and merging.

Kept in a separate file so the module-level asyncio mark in
test_extraction.py does not apply to these sync tests.
"""

from __future__ import annotations


def test_node_variants():
    from app.services.extraction import normalise_tech_stack

    assert normalise_tech_stack("Node, React, PostgreSQL") == "Node.js, React, PostgreSQL"
    assert normalise_tech_stack("NodeJS, React") == "Node.js, React"


def test_preserves_aws_s3():
    """AWS S3 must remain identifiable — not collapsed to just 'AWS'."""
    from app.services.extraction import normalise_tech_stack

    result = normalise_tech_stack("AWS S3, AWS Lambda, Python")
    assert "AWS S3" in result
    assert "AWS Lambda" in result


def test_deduplicates():
    from app.services.extraction import normalise_tech_stack

    result = normalise_tech_stack("Python, Python, FastAPI")
    entries = [e.strip() for e in result.split(",")]
    assert entries.count("Python") == 1


def test_merges_on_apply_updates():
    """apply_updates must merge new tech with existing tech, not replace it."""
    from app.services.interview_state import (
        InterviewStateManager,
        default_interview_progress,
        default_project_data,
    )

    data = default_project_data()
    progress = default_interview_progress()

    InterviewStateManager.apply_updates(data, progress, {"tech_stack": "Python, FastAPI"})
    assert "Python" in data["tech_stack"]
    assert "FastAPI" in data["tech_stack"]

    InterviewStateManager.apply_updates(data, progress, {"tech_stack": "Node.js, PostgreSQL"})
    assert "Python" in data["tech_stack"]
    assert "FastAPI" in data["tech_stack"]
    assert "Node.js" in data["tech_stack"]
    assert "PostgreSQL" in data["tech_stack"]


def test_no_duplicate_after_merge():
    """Merging the same technology twice must not produce duplicates."""
    from app.services.interview_state import (
        InterviewStateManager,
        default_interview_progress,
        default_project_data,
    )

    data = default_project_data()
    progress = default_interview_progress()
    InterviewStateManager.apply_updates(data, progress, {"tech_stack": "Python, React"})
    InterviewStateManager.apply_updates(data, progress, {"tech_stack": "Python, PostgreSQL"})
    entries = [e.strip() for e in data["tech_stack"].split(",")]
    assert entries.count("Python") == 1


def test_node_not_duplicated_with_nodejs():
    """'Node' and 'Node.js' in the same stack must deduplicate to one entry."""
    from app.services.extraction import normalise_tech_stack

    result = normalise_tech_stack("Node, Node.js, React")
    entries = [e.strip() for e in result.split(",")]
    assert entries.count("Node.js") == 1
