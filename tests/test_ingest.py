"""Adding a game: file handling and checksums (no real rulebook needed)."""

import hashlib

import pytest

from bgrules import cli, extract, ingest, manifest, server
from test_own_rulebook import make_pdf


def other_pdf(path):
    """A real PDF that isn't the published one, so it fails the checksum."""
    return make_pdf(path, [[("A different edition.", "R", 10)]])


@pytest.fixture
def game(tmp_path, monkeypatch):
    """A one-document game whose official copy is `good`; returns (download source, installed path)."""
    monkeypatch.setenv("BGRULES_HOME", str(tmp_path / "home"))
    source = tmp_path / "published.pdf"
    doc = {"id": "rules", "title": "Rules", "url": source.as_uri(), "sha256": hashlib.sha256(b"good").hexdigest()}
    monkeypatch.setattr(manifest, "load", lambda: {"demo": {"editions": {"1": {"docs": [doc]}}}})
    installed = tmp_path / "home" / "pdfs" / "demo" / "1" / "rules.pdf"
    installed.parent.mkdir(parents=True)
    return source, installed


def test_refused_download_leaves_installed_copy(game):
    source, installed = game
    installed.write_bytes(b"older copy")
    other_pdf(source)
    with pytest.raises(ingest.IngestError, match="Checksum mismatch.*uv tool upgrade boardgame-rules-mcp.*Claude Desktop extension"):
        ingest.add("demo", log=lambda m: None)
    assert installed.read_bytes() == b"older copy"
    assert not installed.with_suffix(".part").exists()


def test_refused_file_leaves_installed_copy(game, tmp_path):
    _, installed = game
    installed.write_bytes(b"good")
    other = tmp_path / "other.pdf"
    other_pdf(other)
    with pytest.raises(ingest.IngestError, match="Checksum mismatch"):
        ingest.add("demo", file=str(other), log=lambda m: None)
    assert installed.read_bytes() == b"good"


def test_missing_file_is_a_clear_error(game, capsys):
    assert cli.main(["add", "demo", "--file", "/no/such/rules.pdf"]) == 1
    assert "No such file: /no/such/rules.pdf" in capsys.readouterr().err


NOT_A_PDF = b"<!DOCTYPE html><html><body>Dropbox preview</body></html>"


def test_file_that_isnt_a_pdf_is_a_one_line_error(game, tmp_path, capsys):
    _, installed = game
    installed.write_bytes(b"good")
    page = tmp_path / "notes.pdf"
    page.write_bytes(NOT_A_PDF)
    assert cli.main(["add", "demo", "--file", str(page)]) == 1
    err = capsys.readouterr().err
    assert err.strip() == ("error: notes.pdf isn't a PDF: it may be a web page saved under the rulebook's name. "
                           "demo downloads its rulebook from the publisher: add it again without a file. "
                           "Any installed copy is unchanged.")
    assert installed.read_bytes() == b"good"
    assert not installed.with_suffix(".part").exists()


def test_file_that_isnt_a_pdf_names_the_download_page(game, tmp_path, monkeypatch):
    doc = {"id": "rules", "title": "Rules", "source": "user_supplied", "download_page": "https://example.com/files"}
    monkeypatch.setattr(manifest, "load", lambda: {"demo": {"editions": {"1": {"docs": [doc]}}}})
    page = tmp_path / "notes.pdf"
    page.write_bytes(NOT_A_PDF)
    with pytest.raises(ingest.IngestError, match="Download the rulebook again from https://example.com/files and"):
        ingest.add("demo", file=str(page), log=lambda m: None)


def test_download_that_isnt_a_pdf_leaves_installed_copy(game):
    source, installed = game
    installed.write_bytes(b"older copy")
    source.write_bytes(NOT_A_PDF)
    with pytest.raises(ingest.IngestError, match="The file downloaded from .* couldn't be read as a PDF, so nothing was changed"):
        ingest.add("demo", log=lambda m: None)
    assert installed.read_bytes() == b"older copy"
    assert not installed.with_suffix(".part").exists()


def test_add_game_reports_a_file_that_isnt_a_pdf(game, tmp_path):
    page = tmp_path / "notes.pdf"
    page.write_bytes(NOT_A_PDF)
    result = server._add_job("demo", None, str(page), None)
    assert result["added"] is False
    assert result["error"].startswith("notes.pdf isn't a PDF")


def test_a_pdf_that_fails_to_index_leaves_installed_copy(game, tmp_path, monkeypatch):
    # e.g. damaged past the header, or scanned pages on a system without OCR
    _, installed = game
    installed.write_bytes(b"older copy")
    doc = {"id": "rules", "title": "Rules", "source": "user_supplied", "download_page": "https://example.com/files"}
    monkeypatch.setattr(manifest, "load", lambda: {"demo": {"editions": {"1": {"docs": [doc]}}}})
    seen = []

    def broken(path, hints):
        seen.append(path)
        raise RuntimeError("Pages [1] have no text, only images, so they need OCR.")

    monkeypatch.setattr(ingest, "extract_lines", broken)
    with pytest.raises(ingest.IngestError, match="need OCR. Any installed copy is unchanged."):
        ingest.add("demo", file=str(other_pdf(tmp_path / "scan.pdf")), log=lambda m: None)
    assert seen == [str(installed.with_suffix(".part"))]
    assert installed.read_bytes() == b"older copy"
    assert not installed.with_suffix(".part").exists()


def test_a_damaged_pdf_is_a_one_line_error(game, tmp_path, monkeypatch):
    _, installed = game
    installed.write_bytes(b"older copy")
    doc = {"id": "rules", "title": "Rules", "source": "user_supplied", "download_page": "https://example.com/files"}
    monkeypatch.setattr(manifest, "load", lambda: {"demo": {"editions": {"1": {"docs": [doc]}}}})
    broken = tmp_path / "rules.pdf"
    broken.write_bytes(b"%PDF-1.4\nnot really")
    with pytest.raises(ingest.IngestError) as e:
        ingest.add("demo", file=str(broken), log=lambda m: None)
    assert str(e.value) == ("rules.pdf couldn't be read as a PDF: it may be damaged or only partly downloaded. Download "
                            "the rulebook again from https://example.com/files and add that file. Any installed copy is unchanged.")
    assert installed.read_bytes() == b"older copy"


def test_hints_that_dont_fit_the_pdf_are_not_called_damage(game, monkeypatch):
    # a row break through a line of text is a mistake in the manifest, not in the file
    _, installed = game
    installed.write_bytes(b"%PDF-1.4\ninstalled")
    doc = {"id": "rules", "title": "Rules", "source": "user_supplied", "download_page": "https://example.com/files"}
    monkeypatch.setattr(manifest, "load", lambda: {"demo": {"editions": {"1": {"docs": [doc]}}}})

    def misfit(path, hints):
        raise extract.HintError("row_breaks: y=425 on page 4 cuts through the line 'effect.'")

    monkeypatch.setattr(ingest, "extract_lines", misfit)
    with pytest.raises(ingest.IngestError) as e:
        ingest.add("demo", log=lambda m: None)
    assert str(e.value) == ("The extraction hints for Rules don't fit its PDF (row_breaks: y=425 on page 4 cuts "
                            "through the line 'effect.'): it may be a different printing. Report it at "
                            "https://github.com/sbcooney/boardgame-rules-mcp/issues.")
    assert installed.exists()


def test_a_damaged_installed_copy_is_named_on_reindex(game, monkeypatch):
    # no link to blame: a document the user downloads, already installed
    _, installed = game
    installed.write_bytes(b"%PDF-1.4\nnot really")
    doc = {"id": "rules", "title": "Rules", "source": "user_supplied", "download_page": "https://example.com/files"}
    monkeypatch.setattr(manifest, "load", lambda: {"demo": {"editions": {"1": {"docs": [doc]}}}})
    with pytest.raises(ingest.IngestError, match=r"The installed copy of Rules \(.*rules.pdf\) couldn't be read as a PDF"):
        ingest.add("demo", log=lambda m: None)
    assert installed.exists()


def test_unknown_game_message(game, capsys):
    assert cli.main(["add", "chess"]) == 1
    assert capsys.readouterr().err.strip() == (
        "error: Unknown game 'chess'. Known games: demo\n"
        "Request it: https://github.com/sbcooney/boardgame-rules-mcp/issues/new?template=game-request.yml&title=Game%20request%3A%20chess&game=chess\n"
        "Or add your own copy of its rulebook: bgrules add chess --file /path/to/rules.pdf (or --url <link to the PDF>)"
    )


def test_add_installs_what_it_can_and_lists_files_to_supply(game, monkeypatch):
    source, installed = game
    source.write_bytes(b"good")
    rules = manifest.load()["demo"]["editions"]["1"]["docs"][0]
    guide = {"id": "guide", "title": "Guide", "source": "user_supplied", "download_page": "https://example.com/files"}
    monkeypatch.setattr(manifest, "load", lambda: {"demo": {"editions": {"1": {"docs": [rules, guide]}}}})
    monkeypatch.setattr(ingest, "extract_lines", lambda path, hints: [])
    logged = []
    ingest.add("demo", log=logged.append)
    assert installed.read_bytes() == b"good"
    assert any("Download it from https://example.com/files" in m for m in logged)
    with pytest.raises(ingest.IngestError, match="Download it from"):
        ingest.add("demo", doc_id="guide", log=lambda m: None)


def test_installed_copy_of_a_user_supplied_document_is_reindexed(game, monkeypatch):
    # e.g. a bundled hints fix for a rulebook only the user can download
    _, installed = game
    installed.write_bytes(b"good")
    doc = {"id": "rules", "title": "Rules", "source": "user_supplied", "download_page": "https://example.com/files",
           "expected_sha256": hashlib.sha256(b"good").hexdigest()}
    monkeypatch.setattr(manifest, "load", lambda: {"demo": {"editions": {"1": {"docs": [doc]}}}})
    extracted = []
    monkeypatch.setattr(ingest, "extract_lines", lambda path, hints: extracted.append(path) or [])
    assert ingest.add("demo", log=lambda m: None)[0]["doc"] == "Rules"
    assert extracted == [str(installed)]


def test_downloads_trust_the_os_store_unless_a_bundle_is_chosen(monkeypatch):
    import ssl

    import truststore

    monkeypatch.delenv("SSL_CERT_FILE", raising=False)
    monkeypatch.delenv("SSL_CERT_DIR", raising=False)
    assert isinstance(ingest._ssl_context(), truststore.SSLContext)
    # A company proxy's certificate, say: the OS store would ignore it.
    monkeypatch.setenv("SSL_CERT_FILE", "/etc/ssl/company-proxy.pem")
    context = ingest._ssl_context()
    assert isinstance(context, ssl.SSLContext) and not isinstance(context, truststore.SSLContext)


def test_optional_documents_install_only_when_named(game, monkeypatch, tmp_path):
    # Nobody gets asked about an expansion they don't own; once added, re-adding the game keeps it.
    source, installed = game
    source.write_bytes(b"good")
    rules = manifest.load()["demo"]["editions"]["1"]["docs"][0]
    expansion_source = tmp_path / "expansion.pdf"
    expansion_source.write_bytes(b"more")
    expansion = {"id": "expansion", "title": "Expansion", "optional": True, "url": expansion_source.as_uri(),
                 "sha256": hashlib.sha256(b"more").hexdigest()}
    monkeypatch.setattr(manifest, "load", lambda: {"demo": {"editions": {"1": {"docs": [rules, expansion]}}}})
    monkeypatch.setattr(ingest, "extract_lines", lambda path, hints: [])
    logged = []
    assert [r["doc"] for r in ingest.add("demo", log=logged.append)] == ["Rules"]
    assert any("Not installed: 'Expansion' (optional" in m and "--doc expansion" in m for m in logged)
    assert [r["doc"] for r in ingest.add("demo", doc_id="expansion", log=lambda m: None)] == ["Expansion"]
    logged.clear()
    assert [r["doc"] for r in ingest.add("demo", log=logged.append)] == ["Rules", "Expansion"]
    assert not any("Not installed" in m for m in logged)


def test_a_file_without_a_document_isnt_taken_for_the_base_rulebook(game, monkeypatch, tmp_path):
    # `bgrules add wyrmspan --file Wyr_DA_Rulebook_r10.pdf`: which document is it?
    rules = manifest.load()["demo"]["editions"]["1"]["docs"][0]
    expansion = {"id": "expansion", "title": "Expansion", "optional": True, "url": "https://example.com/x.pdf", "sha256": "0" * 64}
    monkeypatch.setattr(manifest, "load", lambda: {"demo": {"editions": {"1": {"docs": [rules, expansion]}}}})
    with pytest.raises(ingest.IngestError, match=r"several documents \['rules', 'expansion'\]; say which one"):
        ingest.add("demo", file=str(other_pdf(tmp_path / "x.pdf")), log=lambda m: None)


def test_an_optional_document_to_download_by_hand_gives_its_page(game, monkeypatch):
    source, _ = game
    source.write_bytes(b"good")
    rules = manifest.load()["demo"]["editions"]["1"]["docs"][0]
    plots = {"id": "plots", "title": "Plots", "optional": True, "source": "user_supplied", "download_page": "https://example.com/files"}
    monkeypatch.setattr(manifest, "load", lambda: {"demo": {"editions": {"1": {"docs": [rules, plots]}}}})
    monkeypatch.setattr(ingest, "extract_lines", lambda path, hints: [])
    logged = []
    ingest.add("demo", log=logged.append)
    note = next(m for m in logged if m.startswith("Not installed: 'Plots'"))
    assert "download it from https://example.com/files, then run:" in note and "--doc plots --file" in note
