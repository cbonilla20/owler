"""Rendered files (decision 111): converters, locators, routing, email facts, verify, evidence and drift. Offline;
the fixtures are built here (a hand-written PDF, minimal OOXML packages, an email, subtitles)."""

import email.message
import io
import json
import shutil
import zipfile
from pathlib import Path

import pytest

from owler import drift, media, query
from owler.config import Config
from owler.engine import Engine
from owler.schema import load_schema
from owler.sources import chunk_blob, chunk_text_from_locator

# ---- fixtures -----------------------------------------------------------------------------------------------------

def make_pdf(pages: list[list[str]]) -> bytes:
    """A minimal PDF with one Helvetica text line per string; a page with no lines has no text layer."""
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", None, "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for lines in pages:
        ops = "".join(f"BT /F1 14 Tf 72 {720 - 20 * i} Td ({t}) Tj ET\n" for i, t in enumerate(lines))
        objs.append(f"<< /Length {len(ops)} >>\nstream\n{ops}endstream")
        content = len(objs)
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {content} 0 R "
                    "/Resources << /Font << /F1 3 0 R >> >> >>")
        kids.append(len(objs))
    objs[1] = f"<< /Type /Pages /Kids [{' '.join(f'{k} 0 R' for k in kids)}] /Count {len(kids)} >>"
    out, offs = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, start=1):
        offs.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n".encode()
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{o:010d} 00000 n \n" for o in offs).encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return out


W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
CT = '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>'


def _p(text: str, style: str | None = None, numbered: bool = False) -> str:
    ppr = ""
    if style or numbered:
        ppr = "<w:pPr>" + (f'<w:pStyle w:val="{style}"/>' if style else "") + \
              ('<w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr>' if numbered else "") + "</w:pPr>"
    return f"<w:p>{ppr}<w:r><w:t xml:space=\"preserve\">{text}</w:t></w:r></w:p>"


CHART = """<c:chartSpace xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart"
 xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><c:chart>
<c:title><c:tx><c:rich><a:p><a:r><a:t>Tickets per quarter</a:t></a:r></a:p></c:rich></c:tx></c:title>
<c:plotArea><c:barChart><c:ser><c:tx><c:strRef><c:strCache><c:pt idx="0"><c:v>Opened</c:v></c:pt></c:strCache>
</c:strRef></c:tx><c:cat><c:strRef><c:strCache><c:pt idx="0"><c:v>Q1</c:v></c:pt><c:pt idx="1"><c:v>Q2</c:v></c:pt>
</c:strCache></c:strRef></c:cat><c:val><c:numRef><c:numCache><c:pt idx="0"><c:v>12</c:v></c:pt><c:pt idx="1">
<c:v>30</c:v></c:pt></c:numCache></c:numRef></c:val></c:ser></c:barChart></c:plotArea></c:chart></c:chartSpace>"""


def make_docx() -> bytes:
    body = "".join([
        _p("Platform glossary", "Title"),
        _p("Ledger", "Heading1"),
        _p("The book of record of every posted entry."),
        _p("Aliases: libro mayor (es), `ledger_v2`"),
        _p("Settlement", "Heading1"),
        _p("The step that moves money between accounts."),
        _p("first item", numbered=True), _p("second item", numbered=True),
        ('<w:tbl><w:tr><w:tc>' + _p("Team") + '</w:tc><w:tc>' + _p("Owner") + '</w:tc></w:tr>'
         '<w:tr><w:tc>' + _p("Data") + '</w:tc><w:tc>' + _p("Lucía") + '</w:tc></w:tr></w:tbl>'),
        ('<w:p><w:r><w:drawing><c:chart xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart" '
         f'xmlns:r="{R_NS}" r:id="rId9"/></w:drawing></w:r></w:p>'),
    ])
    styles = (f'<w:styles xmlns:w="{W_NS}">'
              '<w:style w:styleId="Title"><w:name w:val="Title"/></w:style>'
              '<w:style w:styleId="Heading1"><w:name w:val="heading 1"/></w:style></w:styles>')
    rels = ('<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId9" Type="chart" Target="charts/chart1.xml"/></Relationships>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", CT)
        z.writestr("word/document.xml", f'<w:document xmlns:w="{W_NS}" xmlns:r="{R_NS}"><w:body>{body}</w:body></w:document>')
        z.writestr("word/styles.xml", styles)
        z.writestr("word/_rels/document.xml.rels", rels)
        z.writestr("word/charts/chart1.xml", CHART)
    return buf.getvalue()


P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"


def _sp(text: str, ph: str | None = None) -> str:
    nv = f'<p:nvSpPr><p:nvPr><p:ph type="{ph}"/></p:nvPr></p:nvSpPr>' if ph else "<p:nvSpPr><p:nvPr/></p:nvSpPr>"
    paras = "".join(f"<a:p><a:r><a:t>{t}</a:t></a:r></a:p>" for t in text.split("\n"))
    return f"<p:sp>{nv}<p:txBody>{paras}</p:txBody></p:sp>"


def make_pptx() -> bytes:
    rel = 'xmlns="http://schemas.openxmlformats.org/package/2006/relationships"'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", CT)
        z.writestr("ppt/presentation.xml", f'<p:presentation xmlns:p="{P_NS}" xmlns:r="{R_NS}"><p:sldIdLst>'
                   '<p:sldId id="257" r:id="rId3"/><p:sldId id="256" r:id="rId2"/></p:sldIdLst></p:presentation>')
        z.writestr("ppt/_rels/presentation.xml.rels", f'<Relationships {rel}>'
                   '<Relationship Id="rId2" Type="slide" Target="slides/slide1.xml"/>'
                   '<Relationship Id="rId3" Type="slide" Target="slides/slide2.xml"/></Relationships>')
        for n, (title, body) in {1: ("Roadmap", "Billing moves to the ledger\nQ3 launch"),
                                 2: ("Why now", "Costs doubled")}.items():
            frame = ('<p:graphicFrame><a:graphic><a:graphicData><c:chart xmlns:c="http://schemas.openxmlformats.org/'
                     'drawingml/2006/chart" r:id="rId7"/></a:graphicData></a:graphic></p:graphicFrame>') if n == 1 else ""
            z.writestr(f"ppt/slides/slide{n}.xml", f'<p:sld xmlns:p="{P_NS}" xmlns:a="{A_NS}" xmlns:r="{R_NS}">'
                       f'<p:cSld><p:spTree>{_sp(title, "title")}{_sp(body)}{frame}</p:spTree></p:cSld></p:sld>')
        z.writestr("ppt/slides/_rels/slide1.xml.rels", f'<Relationships {rel}>'
                   '<Relationship Id="rId7" Type="chart" Target="../charts/chart1.xml"/>'
                   '<Relationship Id="rId8" Type="notesSlide" Target="../notesSlides/notesSlide1.xml"/></Relationships>')
        z.writestr("ppt/charts/chart1.xml", CHART)
        z.writestr("ppt/notesSlides/notesSlide1.xml", f'<p:notes xmlns:p="{P_NS}" xmlns:a="{A_NS}"><p:cSld><p:spTree>'
                   f'{_sp("Mention the audit finding", "body")}</p:spTree></p:cSld></p:notes>')
    return buf.getvalue()


def make_xlsx(lead: str = "lucia") -> bytes:
    openpyxl = pytest.importorskip("openpyxl")
    import datetime
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Owners"
    ws.append(["component", "team", "since", "headcount"])
    ws.append(["Ledger", "data", datetime.datetime(2025, 6, 30), 4.0])
    ws.append([None, None, None, None])
    ws.append(["Billing", lead, datetime.date(2024, 1, 2), 2])
    wb.create_sheet("Notes").append(["ignored"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def make_email() -> bytes:
    m = email.message.EmailMessage()
    m["Subject"] = "Ledger cut-over"
    m["From"] = "Ana Ruiz <Ana@Example.com>"
    m["To"] = "ops@example.com, Bo <bo@example.com>"
    m["Cc"] = "audit@example.com"
    m["Date"] = "Tue, 02 Dec 2025 10:15:00 +0100"
    m["Message-ID"] = "<abc123@example.com>"
    m["In-Reply-To"] = "<root1@example.com>"
    m.set_content("Hi all,\n\n# not a heading\nFrom: someone quoted <x@y.z>\n\nThe cut-over is on Friday.\n")
    m.add_attachment(b"%PDF-1.4", maintype="application", subtype="pdf", filename="plan.pdf")
    return bytes(m)


SRT = """1
00:00:01,000 --> 00:00:04,200
Welcome to the <i>review</i>.

2
00:00:04,500 --> 00:00:09,000
The ledger ships in Q3.
"""

VTT = """WEBVTT

intro
00:01.000 --> 00:04.000 align:start
<v Ana>We chose DuckDB.</v>
"""


# ---- converters ---------------------------------------------------------------------------------------------------

def test_pdf_pages_become_chunks_with_page_numbers():
    pytest.importorskip("pypdfium2")
    r = media.render_pdf(make_pdf([["The ledger records every entry."], [], ["Billing reads the ledger."]]))
    assert r.text.split("\f")[0].strip() == "The ledger records every entry."
    assert r.notes == {"pages": 3, "pages_without_text": [2]}
    assert r.converter["name"] == "pypdfium2"
    chunks = chunk_blob("pdf", r.text)
    assert [(loc["page"], t.strip()) for t, loc in chunks] == [(1, "The ledger records every entry."),
                                                              (3, "Billing reads the ledger.")]
    assert all(chunk_text_from_locator(r.text, loc) == t for t, loc in chunks)
    assert media.render_pdf(make_pdf([["a"]])).text == media.render_pdf(make_pdf([["a"]])).text   # deterministic


@pytest.mark.skipif(not shutil.which("tesseract"), reason="tesseract not installed")
def test_ocr_reads_a_page_without_text_layer():
    pdfium = pytest.importorskip("pypdfium2")
    pdf = pdfium.PdfDocument(make_pdf([["INVOICE NUMBER 4471"]]))
    pgm = media._pgm(pdf[0].render(scale=300 / 72, grayscale=True))       # the page as a picture: no text layer
    r = media.render_image(pgm, True, ".pgm")
    assert "4471" in r.text and r.converter["name"] == "tesseract" and r.converter["lang"] == "eng"
    assert chunk_blob("image", r.text)[0][1]["page"] == 1


def test_xlsx_rows_keep_sheet_and_row():
    r = media.render_xlsx(make_xlsx(), sheets=["Owners"])
    items = [json.loads(ln) for ln in r.text.splitlines()]
    assert items[0] == {"_sheet": "Owners", "_row": 2, "component": "Ledger", "team": "data", "since": "2025-06-30",
                        "headcount": 4}
    assert items[1]["_row"] == 4 and items[1]["since"] == "2024-01-02"          # empty row 3 skipped, row kept
    assert r.notes == {"rows": {"Owners": 2}}
    t, loc = chunk_blob("xlsx", r.text)[1]
    assert (loc["sheet"], loc["row"]) == ("Owners", 4) and chunk_text_from_locator(r.text, loc) == t
    assert media.location(loc, {}, '"team": "lucia"') == "Owners!row 4, column team"


def test_docx_becomes_markdown_with_tables_lists_and_chart_data():
    r = media.render_docx(make_docx())
    assert r.text.startswith("# Platform glossary\n\n## Ledger\n\nThe book of record of every posted entry.")
    assert "- first item\n- second item" in r.text
    assert "| Team | Owner |\n|---|---|\n| Data | Lucía |" in r.text
    assert "Chart: Tickets per quarter\n\n| category | Opened |\n|---|---|\n| Q1 | 12 |\n| Q2 | 30 |" in r.text
    assert r.notes == {"tables": 1, "charts": 1}


def test_pptx_slides_in_presentation_order_with_notes_and_charts():
    r = media.render_pptx(make_pptx())
    assert r.text.index("## Slide 1: Why now") < r.text.index("## Slide 2: Roadmap")   # sldIdLst order, not file names
    assert "### Notes\n\nMention the audit finding" in r.text and "| Q2 | 30 |" in r.text
    slides = {loc["slide"] for _, loc in chunk_blob("pptx", r.text)}
    assert slides == {1, 2}
    notes = next(loc for t, loc in chunk_blob("pptx", r.text) if "audit finding" in t)
    assert notes["slide"] == 2


def test_html_to_markdown():
    html = ("<html><head><title>x</title><script>var a=1</script></head><body><h1>Runbook</h1>"
            "<p>Restart   the <b>ledger</b>.</p><ul><li>one</li><li>two</li></ul>"
            "<table><tr><th>k</th><th>v</th></tr><tr><td>a</td><td>1</td></tr></table></body></html>")
    assert media.render_html(html.encode()).text == (
        "# Runbook\n\nRestart the ledger.\n\n- one\n- two\n\n| k | v |\n|---|---|\n| a | 1 |")


def test_email_rendition_and_header_facts():
    r = media.render_email(make_email())
    assert r.text.startswith("# Ledger cut-over\n\nMessage-ID: <abc123@example.com>\nDate: Tue, 02 Dec 2025")
    assert "\\# not a heading" in r.text and r.notes == {"messages": 1, "attachments": 1}
    facts = {(f.predicate, f.value) for f in media.email_facts(r.text)}
    assert facts == {("subject", "Ledger cut-over"), ("sentBy", "ana@example.com"), ("displayName", "Ana Ruiz"),
                     ("sentTo", "ops@example.com"), ("sentTo", "bo@example.com"), ("displayName", "Bo"),
                     ("copiedTo", "audit@example.com"), ("sentOn", "2025-12-02T10:15:00+01:00"),
                     ("inReplyTo", "root1@example.com"), ("attachment", "plan.pdf")}
    assert all(r.text[f.pos: f.pos + len(f.quote)] == f.quote for f in media.email_facts(r.text))
    assert not any("x@y.z" in f.value for f in media.email_facts(r.text))      # a quoted From: in the body is body


def test_mbox_holds_several_messages():
    one = make_email()
    box = b"From ana@example.com Tue Dec  2 10:15:00 2025\n" + one + b"\nFrom bo@example.com Tue Dec  2 11:00:00 2025\n" \
        + one.replace(b"abc123@", b"def456@").replace(b"Ledger cut-over", b"Re: Ledger cut-over")
    r = media.render_email(box)
    assert r.notes["messages"] == 2
    assert {f.message for f in media.email_facts(r.text)} == {"abc123@example.com", "def456@example.com",
                                                             "ana@example.com", "bo@example.com"}


def test_subtitles_and_time_locators():
    r = media.render_subtitles(SRT.encode())
    assert r.text == ("[00:00:01.000 --> 00:00:04.200] Welcome to the review.\n"
                      "[00:00:04.500 --> 00:00:09.000] The ledger ships in Q3.")
    (t, loc), = chunk_blob("subtitles", r.text)
    assert (loc["t0"], loc["t1"]) == ("00:00:01.000", "00:00:09.000") and chunk_text_from_locator(r.text, loc) == t
    assert media.render_subtitles(VTT.encode()).text == "[00:00:01.000 --> 00:00:04.000] Ana: We chose DuckDB."
    long = "\n".join(f"[00:00:{i:02d}.000 --> 00:00:{i:02d}.500] " + "word " * 60 for i in range(10))
    parts = media.timed_chunks(long)
    assert len(parts) > 1 and "".join(t + "\n" for t, _ in parts).strip() == long.strip()


def test_audio_needs_a_transcriber():
    with pytest.raises(media.MissingConverter, match="transcriber"):
        media.render_audio(b"RIFF", None, ".wav")


def test_detect_by_bytes_then_extension(tmp_path):
    files = {"a.bin": make_pdf([["x"]]), "b.docx": make_docx(), "c.pptx": make_pptx(), "d.eml": make_email(),
             "e.srt": SRT.encode(), "f.vtt": VTT.encode(), "g.html": b"<!DOCTYPE html><p>x</p>", "h.md": b"# x",
             "i.png": b"\x89PNG\r\n\x1a\n...", "j.dat": b"\x00\x01"}
    for n, b in files.items():
        (tmp_path / n).write_bytes(b)
    got = {n: media.detect(tmp_path / n) for n in files}
    assert got == {"a.bin": "pdf", "b.docx": "docx", "c.pptx": "pptx", "d.eml": "email", "e.srt": "subtitles",
                   "f.vtt": "subtitles", "g.html": "html", "h.md": "markdown", "i.png": "image", "j.dat": None}


# ---- in a store -------------------------------------------------------------------------------------------------

SCHEMA = """
version: media-test
extends: [core, glossary, email]
classes:
  Team:
    description: A team.
    key_pattern: '[a-z]+'
    key_case: lower
predicates:
  ownedBy:
    description: The component is owned by the team.
    domain: Component
    range: Team
    functional: true
route:
  "owners/*.xlsx": owners
sources:
  owners:
    format: xlsx
    sheets: [Owners]
    map:
      - class: Component
        label: "{component}"
        facts:
          ownedBy: {class: Team, key: "{team}"}
  glossary_doc:
    format: docx
    glossary: true
  mail:
    format: email
  deck:
    format: pptx
  report:
    format: pdf
"""


def _store(tmp_path):
    dom = tmp_path / "domain"
    dom.mkdir()
    (dom / "schema.yaml").write_text(SCHEMA)
    cfg = Config.load(tmp_path / "home", dom)
    cfg.embed_provider, cfg.embed_dim = "hash", 64
    return Engine(cfg, replay_only=True, decision=False)


def _facts(eng):
    return {(r[0], r[1], r[2]) for r in eng.conn.execute(
        "SELECT coalesce(s.canonical_key, s.label), a.predicate, coalesce(o.canonical_key, o.label, a.object) "
        "FROM assertion a JOIN entity s ON s.id=a.subject LEFT JOIN entity o ON o.id=a.object AND a.object_is_entity "
        "WHERE a.status='accepted'").fetchall()}


def test_rendered_files_in_a_store_verify_and_cite_locations(tmp_path):
    eng = _store(tmp_path)
    src = tmp_path / "in"
    (src / "owners").mkdir(parents=True)
    (src / "owners" / "teams.xlsx").write_bytes(make_xlsx())
    (src / "glossary.docx").write_bytes(make_docx())
    (src / "cutover.eml").write_bytes(make_email())
    by_kind, skipped = media.route_files(eng.schema, sorted(p for p in src.rglob("*") if p.is_file()), src)
    assert {k: [p.name for p in v] for k, v in by_kind.items()} == {
        "glossary_doc": ["glossary.docx"], "mail": ["cutover.eml"], "owners": ["teams.xlsx"]} and skipped == []
    out = {k: eng.ingest_file(fs[0], k) for k, fs in by_kind.items()}
    assert out["owners"]["rendered"] == {"rows": {"Owners": 2}} and out["owners"]["format"] == "xlsx"
    facts = _facts(eng)
    assert {("Ledger", "ownedBy", "data"), ("Billing", "ownedBy", "lucia")} <= facts
    assert ("Ledger", "definition", "The book of record of every posted entry.") in facts
    assert {("abc123@example.com", "sentBy", "ana@example.com"),
            ("abc123@example.com", "inReplyTo", "root1@example.com")} <= facts
    v = query.verify(eng)
    assert v["bad_evidence"] == [] and v["provenance_completeness"] == 1.0
    aid = eng.conn.execute("SELECT a.id FROM assertion a JOIN entity e ON e.id=a.subject WHERE e.label='Billing' "
                           "AND a.predicate='ownedBy'").fetchone()[0]
    ev = query.evidence(eng, aid)["evidence"][0]
    assert ev["verified"] and ev["location"] == "Owners!row 4, column team"
    run = json.loads(eng.conn.execute("SELECT params FROM run WHERE params LIKE '%teams.xlsx%'").fetchone()[0])
    assert run["origin"]["converter"]["name"] == "openpyxl" and len(run["origin"]["original_sha256"]) == 64
    # same file again: unchanged, no new source
    assert eng.ingest_file(src / "owners" / "teams.xlsx", "owners")["status"] == "unchanged"
    # drift re-renders the changed workbook; untouched files stay unchanged
    assert {r["status"] for r in drift.check(eng)["results"]} == {"unchanged"}
    (src / "owners" / "teams.xlsx").write_bytes(make_xlsx(lead="heidi"))
    res = {r["uri"]: r for r in drift.check(eng)["results"]}
    assert res["file:teams.xlsx"]["status"] == "changed" and res["file:teams.xlsx"]["facts_gone"] == 1
    assert res["file:glossary.docx"]["status"] == "unchanged"
    eng.close()


def test_pdf_and_pptx_evidence_carries_page_and_slide(tmp_path):
    pytest.importorskip("pypdfium2")
    eng = _store(tmp_path)
    (tmp_path / "r.pdf").write_bytes(make_pdf([["Intro"], ["The ledger records every entry."]]))
    (tmp_path / "d.pptx").write_bytes(make_pptx())
    eng.ingest_file(tmp_path / "r.pdf", "report")
    eng.ingest_file(tmp_path / "d.pptx", "deck")
    locs = [json.loads(r[0]) for r in eng.conn.execute("SELECT locator FROM chunk ORDER BY ord")]
    assert {loc.get("page") for loc in locs} >= {1, 2} and {loc.get("slide") for loc in locs} >= {1, 2}
    assert media.location({"page": 2}) == "page 2" and media.location({"t0": "a", "t1": "b"}) == "a-b"
    eng.close()


def test_schema_checks_media_options(tmp_path):
    bad = tmp_path / "schema.yaml"
    bad.write_text("version: x\nextends: [core]\nroute: {'*.pdf': nope}\nsources:\n"
                   "  a: {format: markdown, ocr: true}\n  b: {format: csv, sheets: [x]}\n  c: {format: email}\n")
    with pytest.raises(ValueError) as e:
        load_schema(bad)
    msg = str(e.value)
    assert "route '*.pdf': source kind 'nope' undefined" in msg and "ocr needs format pdf or image" in msg
    assert "sheets and header_row need format xlsx" in msg and "email needs the email pack" in msg


def test_unroutable_files_are_reported_not_guessed(tmp_path):
    sc = load_schema(Path(__file__).resolve().parents[1] / "examples" / "software-gold50" / "schema.yaml")
    (tmp_path / "x.docx").write_bytes(make_docx())
    (tmp_path / "y.dat").write_bytes(b"\x00")
    by_kind, skipped = media.route_files(sc, [tmp_path / "x.docx", tmp_path / "y.dat"], tmp_path)
    assert by_kind == {}
    assert [s["reason"] for s in skipped] == ["no source kind has format 'docx'", "unknown file type"]
