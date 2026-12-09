"""Tests for GitHub service utility functions."""
import pytest
from app.services.github_service import extract_issue_links_from_text


@pytest.mark.parametrize("text,expected", [
    ("Fixes #42", [(42, "fixes")]),
    ("Closes #100", [(100, "closes")]),
    ("Resolves #7", [(7, "resolves")]),
    ("fixes #1 and closes #2", [(1, "fixes"), (2, "closes")]),
    ("FIXES #99", [(99, "fixes")]),
    ("No issue reference here", []),
    ("", []),
    (None, []),
    ("Related to #5 but does not fix it", []),  # 'Related to' is not a closing keyword
    ("Fixes #42.\nCloses #43.", [(42, "fixes"), (43, "closes")]),
])
def test_extract_issue_links(text, expected):
    result = extract_issue_links_from_text(text)
    assert result == expected
