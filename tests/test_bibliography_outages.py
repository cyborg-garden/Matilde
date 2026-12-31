"""Offline regressions through the CLI and the Hermes bibliography tool."""

import http.client
import json
import urllib.error

import pytest

from matilde_plugin import tools
from matilde_plugin.engine import citations, cli


@pytest.mark.parametrize("entry_point", ["cli", "hermes"])
@pytest.mark.parametrize("outage", ["timeout", "truncated", "invalid encoding", "null JSON", 429, 503])
def test_bibliography_skips_failed_provider_and_reports_incomplete_checks(
    entry_point, outage, monkeypatch, tmp_path, capsys,
):
    calls = []

    def urlopen(request, *, timeout):
        url = request.full_url
        calls.append((url, timeout))
        if url.startswith(citations.CROSSREF_BASE):
            if outage == "timeout":
                raise TimeoutError("fixture provider timed out")
            if outage == "truncated":
                raise http.client.IncompleteRead(b"{", 3)
            if outage == "invalid encoding":
                return InvalidEncodingResponse(None)
            if outage == "null JSON":
                return Response(None)
            raise urllib.error.HTTPError(url, outage, "fixture outage", {"Retry-After": "60"}, None)
        if url.startswith(citations.OPENALEX_BASE) and url.endswith("/first"):
            return Response({"id": "https://openalex.org/W1", "display_name": "Example study",
                             "publication_year": 2024, "is_retracted": True})
        if url.startswith(citations.DATACITE_BASE) and url.endswith("/third"):
            return Response({"data": {"attributes": {"titles": [{"title": "Third study"}],
                                                      "publicationYear": 2024}}})
        raise urllib.error.HTTPError(url, 404, "fixture miss", {}, None)

    def no_retry(seconds):
        pytest.fail(f"bibliography waited to retry the provider for {seconds}s")

    monkeypatch.setattr(citations.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(citations, "_retry_after_seconds", lambda *args: no_retry(60))
    monkeypatch.setattr(citations, "RETRY_BASE_DELAY", 0)
    references = [
        {"doi": "10.5555/first", "title": "Example study"},
        {"doi": "10.5555/second", "title": "Second study"},
        {"doi": "10.5555/third", "title": "Third study"},
    ]
    if entry_point == "cli":
        bib = tmp_path / "refs.bib"
        bib.write_text("\n".join(
            f"@article{{ref{i}, title={{{item['title']}}}, doi={{{item['doi']}}}}}"
            for i, item in enumerate(references)
        ), encoding="utf-8")
        assert cli.main([str(bib), "--json"]) == 1  # retraction still fails the gate
        report = json.loads(capsys.readouterr().out)
    else:
        report = json.loads(tools._handle_verify_bibliography({"references": references}))

    assert report["count"] == 3
    assert list(report["providers_skipped"]) == ["Crossref"]
    assert [row["verdict"] for row in report["results"]] == ["retracted", "unverifiable", "warnings"]
    assert [timeout for url, timeout in calls if url.startswith(citations.CROSSREF_BASE)] == [3.0]


class Response:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def read(self):
        return json.dumps(self.payload).encode()


class InvalidEncodingResponse(Response):
    def read(self):
        return b"\xff"


def test_outage_is_scoped_to_one_bibliography_and_a_404_does_not_skip_provider(
    monkeypatch, tmp_path, capsys,
):
    crossref_calls = []

    def fetch(url, **kwargs):
        if url.startswith(citations.CROSSREF_BASE):
            crossref_calls.append(url)
            if len(crossref_calls) == 1:
                raise TimeoutError("fixture provider timed out")
            if url.endswith("/present"):
                return {"message": {"title": ["Example study"]}}
        raise LookupError("fixture miss")

    monkeypatch.setattr(citations, "default_fetch", fetch)
    bibliography = tmp_path / "refs.bib"
    bibliography.write_text(
        "@article{missing, title={Missing study}, doi={10.5555/missing}}\n"
        "@article{present, title={Example study}, doi={10.5555/present}}\n",
        encoding="utf-8",
    )

    assert cli.main([str(bibliography)]) == 0
    first_report = capsys.readouterr().out
    assert "Providers skipped after an outage: Crossref (TimeoutError)." in first_report
    assert "unverifiable=2" in first_report
    assert len(crossref_calls) == 1

    assert cli.main([str(bibliography), "--json"]) == 1
    second_report = json.loads(capsys.readouterr().out)
    assert second_report["providers_skipped"] == {}
    assert [row["verdict"] for row in second_report["results"]] == ["not_found", "verified"]
    assert {url.rsplit("/", 1)[-1] for url in crossref_calls[1:]} == {"missing", "present"}


@pytest.mark.parametrize("entry_point", ["cli", "hermes"])
@pytest.mark.parametrize(("crossref_response", "verdict", "existence"), [
    ("missing", "not_found", "fail"),
    ("null", "unverifiable", "unknown"),
    ("array", "unverifiable", "unknown"),
])
def test_single_doi_requires_provider_misses_for_not_found(
    entry_point, crossref_response, verdict, existence, monkeypatch, capsys,
):
    doi = "10.5555/single-reference"
    contacted = set()

    def urlopen(request, *, timeout):
        url = request.full_url
        assert timeout == 20.0
        for base in (citations.CROSSREF_BASE, citations.OPENALEX_BASE, citations.DATACITE_BASE):
            if url.startswith(base + "/"):
                contacted.add(base)
                break
        else:
            pytest.fail(f"Unexpected provider: {url}")
        if url.startswith(citations.CROSSREF_BASE + "/"):
            if crossref_response == "null":
                return Response(None)
            if crossref_response == "array":
                return Response([])
        raise urllib.error.HTTPError(url, 404, "fixture miss", {}, None)

    monkeypatch.setattr(citations.urllib.request, "urlopen", urlopen)
    if entry_point == "cli":
        assert cli.main(["--doi", doi, "--json"]) == (1 if verdict == "not_found" else 0)
        result = json.loads(capsys.readouterr().out)["results"][0]
        status = result["existence"]["status"]
    else:
        result = json.loads(tools._handle_verify_citation({"doi": doi}))
        status = result["axes"]["existence"]

    assert result["verdict"] == verdict
    assert status == existence
    assert contacted == {citations.CROSSREF_BASE, citations.OPENALEX_BASE, citations.DATACITE_BASE}
