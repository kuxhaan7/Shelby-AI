"""Ingestion: the folder a document sits in decides who can see it."""

from unittest.mock import patch

import pytest

from shelby.rag import ingest

WORDS = " ".join(f"word{i}" for i in range(60))  # long enough to survive the chunker's minimum


def fake_pages(source: str):
    return [{"text": WORDS, "source": source, "page": 1}]


def fake_loader(folder):
    # Pretend each folder holds one PDF named after the folder.
    return fake_pages(f"{folder.name}.pdf")


@pytest.fixture
def root(tmp_path):
    (tmp_path / "public").mkdir()
    (tmp_path / "owner").mkdir()
    return tmp_path


def test_chunks_are_tagged_with_their_folder(root):
    with patch.object(ingest, "load_folder", side_effect=fake_loader):
        chunks = ingest.collect_chunks(root)
    by_source = {c["source"]: c["visibility"] for c in chunks}
    assert by_source == {"public.pdf": "public", "owner.pdf": "owner"}


def test_a_missing_folder_is_skipped(tmp_path):
    (tmp_path / "public").mkdir()
    with patch.object(ingest, "load_folder", side_effect=fake_loader):
        chunks = ingest.collect_chunks(tmp_path)
    assert {c["visibility"] for c in chunks} == {"public"}


def test_nothing_outside_the_two_known_folders_is_read(root):
    (root / "secret-stuff").mkdir()
    seen = []
    with patch.object(ingest, "load_folder", side_effect=lambda f: seen.append(f.name) or []):
        ingest.collect_chunks(root)
    assert sorted(seen) == ["owner", "public"]


def test_the_same_file_name_in_both_folders_is_refused(root):
    with patch.object(ingest, "load_folder", side_effect=lambda f: fake_pages("report.pdf")):
        with pytest.raises(ValueError, match="Duplicate chunk id"):
            ingest.collect_chunks(root)


def test_ingest_with_no_documents_is_an_error(root):
    with patch.object(ingest, "load_folder", return_value=[]):
        with pytest.raises(ValueError, match="No PDFs found"):
            ingest.ingest(root)
