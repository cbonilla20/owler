"""Binary and structured files as text renditions (decision 111).

A PDF, a workbook, a Word or PowerPoint file, an email, a web page, subtitles, a scanned image or a recording is
turned into **text by a pinned converter**, and that text is what the store keeps as the source: chunks, quotes,
`verify`, `evidence` and `drift` work on it exactly as on a markdown file. The original bytes are kept too
(content-addressed), and the converter's name, version and options are recorded in the ingest run's origin, so
`drift` re-renders the file to compare and can tell a changed file from a changed converter.

Tiers, by how deterministic the converter is:

- **0, parsed:** `xlsx` (openpyxl, `owler[docs]`), `pdf` with a text layer (pypdfium2, `owler[docs]`), and with the
  standard library only: `docx`, `pptx` (slides, notes, tables and the data of embedded charts), `html`, `email`
  (`.eml`, mbox) and `subtitles` (`.srt`, `.vtt`). No model.
- **1, fixed-model perception:** `image` and PDF pages without text through Tesseract OCR (`ocr:` on the source),
  `audio` (audio or video files) through ffmpeg and the profile's `transcriber` role (Whisper). Reproducible with
  the same model and version; the converter records both.

Rendition shapes (what `sources.chunk_blob` reads):

- `pdf`, `image`: page texts joined by a form feed; chunks carry `page`.
- `xlsx`: JSON lines, one per non-empty row, with `_sheet` and `_row` next to the header columns; one row per chunk,
  so `map:` works as on CSV; chunks carry `sheet` and `row`.
- `docx`, `pptx`, `html`, `email`: markdown; every markdown feature (blocks, glossary, steps, sections) applies.
  `pptx` chunks carry `slide`; an email starts each message with `# <subject>` and a header block.
- `subtitles`, `audio`: one cue per line, `[HH:MM:SS.mmm --> HH:MM:SS.mmm] text`; chunks carry `t0` and `t1`.
"""

from __future__ import annotations

import io
import json
import re
import shutil
import subprocess
import tempfile
import zipfile
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree as ET

MEDIA_FORMATS = ("pdf", "xlsx", "docx", "pptx", "html", "email", "subtitles", "image", "audio")
MARKDOWN_LIKE = ("docx", "pptx", "html", "email")     # renditions chunked as markdown
PAGED = ("pdf", "image")                             # renditions of pages joined by \f
TIMED = ("subtitles", "audio")                       # renditions of timed cues
TABULAR_MEDIA = ("xlsx",)
EXTRA = {"pdf": "pypdfium2", "xlsx": "openpyxl"}


class MissingConverter(RuntimeError):
    """A converter's library or program is not installed (exit 3 at the CLI)."""


@dataclass
class Rendition:
    text: str
    converter: dict                       # name, version, options: recorded in the run's origin
    notes: dict = field(default_factory=dict)

    @property
    def data(self) -> bytes:
        return self.text.encode("utf-8")


# ---- detection --------------------------------------------------------------------------------------------------

_EXT = {".pdf": "pdf", ".xlsx": "xlsx", ".xlsm": "xlsx", ".docx": "docx", ".pptx": "pptx", ".html": "html",
        ".htm": "html", ".eml": "email", ".mbox": "email", ".srt": "subtitles", ".vtt": "subtitles",
        ".png": "image", ".jpg": "image", ".jpeg": "image", ".tif": "image", ".tiff": "image", ".bmp": "image",
        ".webp": "image", ".gif": "image", ".mp3": "audio", ".wav": "audio", ".m4a": "audio", ".flac": "audio",
        ".ogg": "audio", ".opus": "audio", ".mp4": "audio", ".mov": "audio", ".mkv": "audio", ".webm": "audio",
        ".md": "markdown", ".markdown": "markdown", ".txt": "text", ".csv": "csv", ".json": "json",
        ".jsonl": "json", ".yaml": "yaml", ".yml": "yaml"}


def detect(path: Path, head: bytes | None = None, data: bytes | None = None) -> str | None:
    """The format of a file from its first bytes, then its extension; None when neither says. `data` is the whole
    file when it is already in memory (an object read from a bucket, decision 112): `path` then only gives the name."""
    if data is not None:
        head = data[:4096]
    if head is None:
        with open(path, "rb") as f:
            head = f.read(4096)
    ext = Path(path).suffix.lower()
    if head.startswith(b"%PDF-"):
        return "pdf"
    if head.startswith(b"PK\x03\x04"):
        try:
            names = set(zipfile.ZipFile(io.BytesIO(data) if data is not None else path).namelist())
        except (zipfile.BadZipFile, OSError):
            return None
        if "[Content_Types].xml" in names:
            if "word/document.xml" in names:
                return "docx"
            if "xl/workbook.xml" in names:
                return "xlsx"
            if "ppt/presentation.xml" in names:
                return "pptx"
        return None
    if head[:8] == b"\x89PNG\r\n\x1a\n" or head[:3] == b"\xff\xd8\xff" or head[:4] in (b"II*\x00", b"MM\x00*") \
            or head[:2] == b"BM" or head[:6] in (b"GIF87a", b"GIF89a") or (head[:4] == b"RIFF" and head[8:12] == b"WEBP"):
        return "image"
    if head[:4] in (b"fLaC", b"OggS") or head[:3] == b"ID3" or (head[:4] == b"RIFF" and head[8:12] == b"WAVE") \
            or head[4:8] == b"ftyp" or head[:4] == b"\x1aE\xdf\xa3":
        return "audio"
    text = head.decode("utf-8", errors="replace").lstrip("\ufeff")
    if text.startswith("WEBVTT"):
        return "subtitles"
    if re.match(r"\s*\d+\r?\n\d\d:\d\d:\d\d[,.]\d{3} --> ", text):
        return "subtitles"
    if re.match(r"\s*(<!doctype html|<html)", text, re.IGNORECASE):
        return "html"
    if text.startswith("From ") or re.match(r"(?:(?:Return-Path|Received|Message-ID|From|To|Subject|Date|"
                                            r"MIME-Version|Delivered-To|X-[\w-]+):[^\n]*\r?\n)+", text, re.IGNORECASE):
        if re.search(r"^(From|Subject|Date):", text, re.MULTILINE | re.IGNORECASE):
            return "email"
    return _EXT.get(ext)


# ---- helpers ----------------------------------------------------------------------------------------------------

def _version(module: str) -> str:
    from importlib.metadata import PackageNotFoundError, version
    try:
        return version(module)
    except PackageNotFoundError:
        return "unknown"


def _need(module: str, fmt: str):
    import importlib
    try:
        return importlib.import_module(module)
    except ImportError as e:
        raise MissingConverter(f"format {fmt!r} needs {module}: install owler with the docs extra "
                               f"(uv tool install 'owler[docs]', or uv sync --extra docs)") from e


def _program(name: str, why: str) -> str:
    p = shutil.which(name)
    if not p:
        raise MissingConverter(f"{why} needs the `{name}` program on PATH")
    return p


_CTRL = re.compile(r"[\x00-\x08\x0b\x0e-\x1f\x7f\ufffe\uffff]")


def _clean(text: str) -> str:
    """One newline convention, no control characters (form feed is reserved for page breaks), no trailing blanks."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x0c", "\n")
    text = _CTRL.sub("", text).replace("\x02", "-")
    return "\n".join(ln.rstrip() for ln in text.split("\n")).strip("\n")


def _cell(text: str) -> str:
    return " ".join(text.split()).replace("|", "\\|")


def _md_table(rows: list[list[str]]) -> str:
    rows = [r for r in rows if any(c.strip() for c in r)]
    if not rows:
        return ""
    w = max(len(r) for r in rows)
    rows = [[_cell(c) for c in r] + [""] * (w - len(r)) for r in rows]
    out = ["| " + " | ".join(rows[0]) + " |", "|" + "---|" * w]
    out += ["| " + " | ".join(r) + " |" for r in rows[1:]]
    return "\n".join(out)


# ---- PDF and OCR ------------------------------------------------------------------------------------------------

def _tesseract_version(exe: str) -> str:
    r = subprocess.run([exe, "--version"], capture_output=True, text=True, check=False)
    return (r.stdout or r.stderr).splitlines()[0].strip() if (r.stdout or r.stderr) else "unknown"


def _ocr_file(exe: str, path: Path, lang: str, psm: int) -> str:
    r = subprocess.run([exe, str(path), "stdout", "-l", lang, "--psm", str(psm)], capture_output=True, check=False)
    if r.returncode != 0:
        raise RuntimeError(f"tesseract failed on {path.name}: {r.stderr.decode(errors='replace')[:200]}")
    return r.stdout.decode("utf-8", errors="replace")


def _ocr_opts(ocr) -> dict:
    o = ocr if isinstance(ocr, dict) else {}
    return {"lang": str(o.get("lang", "eng")), "dpi": int(o.get("dpi", 300)), "psm": int(o.get("psm", 3))}


def render_pdf(data: bytes, ocr=None) -> Rendition:
    pdfium = _need("pypdfium2", "pdf")
    pdf = pdfium.PdfDocument(data)
    pages, empty, ocred = [], [], []
    opts = _ocr_opts(ocr) if ocr else None
    exe = _program("tesseract", "ocr on a pdf source") if ocr else None
    try:
        for i in range(len(pdf)):
            page = pdf[i]
            tp = page.get_textpage()
            t = _clean(tp.get_text_range())
            tp.close()
            if not t.strip():
                if exe:
                    bmp = page.render(scale=opts["dpi"] / 72, grayscale=True)
                    with tempfile.TemporaryDirectory() as d:
                        p = Path(d) / "page.pgm"
                        p.write_bytes(_pgm(bmp))
                        t = _clean(_ocr_file(exe, p, opts["lang"], opts["psm"]))
                    ocred.append(i + 1)
                else:
                    empty.append(i + 1)
            pages.append(t)
            page.close()
    finally:
        pdf.close()
    conv = {"name": "pypdfium2", "version": _version("pypdfium2")}
    if ocr:
        conv["ocr"] = {"name": "tesseract", "version": _tesseract_version(exe), **opts}
    notes = {"pages": len(pages)}
    if empty:
        notes["pages_without_text"] = empty      # scanned pages: set `ocr: true` on the source to read them
    if ocred:
        notes["pages_ocr"] = ocred
    return Rendition("\f".join(pages), conv, notes)


def _pgm(bitmap) -> bytes:
    """A grayscale pdfium bitmap as a binary PGM, which Tesseract reads without Pillow."""
    w, h, stride = bitmap.width, bitmap.height, bitmap.stride
    buf = bytes(bitmap.buffer)
    rows = b"".join(buf[y * stride: y * stride + w] for y in range(h))
    return f"P5\n{w} {h}\n255\n".encode() + rows


def render_image(data: bytes, ocr=None, suffix: str = ".png") -> Rendition:
    exe = _program("tesseract", "format 'image' (OCR)")
    opts = _ocr_opts(ocr)
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / f"image{suffix or '.png'}"
        p.write_bytes(data)
        raw = _ocr_file(exe, p, opts["lang"], opts["psm"])
    pages = [_clean(t) for t in raw.split("\x0c")]
    while len(pages) > 1 and not pages[-1].strip():
        pages.pop()
    return Rendition("\f".join(pages), {"name": "tesseract", "version": _tesseract_version(exe), **opts},
                     {"pages": len(pages)})


# ---- Excel ------------------------------------------------------------------------------------------------------

def _xl_value(v):
    import datetime as dt
    if isinstance(v, dt.datetime):
        return v.date().isoformat() if (v.hour, v.minute, v.second, v.microsecond) == (0, 0, 0, 0) else v.isoformat()
    if isinstance(v, dt.date | dt.time):
        return v.isoformat()
    if isinstance(v, float) and v.is_integer():
        return int(v)
    if isinstance(v, str):
        return v.strip() or None
    return v


def render_xlsx(data: bytes, sheets: list[str] | None = None, header_row: int = 1) -> Rendition:
    openpyxl = _need("openpyxl", "xlsx")
    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    lines, counts = [], {}
    try:
        for ws in wb.worksheets:
            if sheets and ws.title not in sheets:
                continue
            header: list[str] | None = None
            n = 0
            for r, row in enumerate(ws.iter_rows(values_only=True), start=1):
                if r < header_row:
                    continue
                if header is None:
                    header, seen = [], {}
                    for c, v in enumerate(row, start=1):
                        name = str(_xl_value(v) or "").strip() or openpyxl.utils.get_column_letter(c)
                        seen[name] = seen.get(name, 0) + 1
                        header.append(name if seen[name] == 1 else f"{name}_{seen[name]}")
                    continue
                item = {h: _xl_value(v) for h, v in zip(header, row, strict=False)}
                item = {k: v for k, v in item.items() if v is not None}
                if not item:
                    continue
                lines.append(json.dumps({"_sheet": ws.title, "_row": r, **item}, ensure_ascii=False, default=str))
                n += 1
            counts[ws.title] = n
    finally:
        wb.close()
    missing = [s for s in (sheets or []) if s not in counts]
    notes = {"rows": counts, **({"sheets_not_found": missing} if missing else {})}
    return Rendition("\n".join(lines), {"name": "openpyxl", "version": _version("openpyxl"),
                                        **({"sheets": sheets} if sheets else {}), "header_row": header_row}, notes)


# ---- Office Open XML (Word, PowerPoint) and their charts --------------------------------------------------------

NS = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
      "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
      "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
      "c": "http://schemas.openxmlformats.org/drawingml/2006/chart",
      "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
      "rel": "http://schemas.openxmlformats.org/package/2006/relationships"}
W, A, P, C, R = (f"{{{NS[k]}}}" for k in ("w", "a", "p", "c", "r"))
OOXML = {"name": "owler-ooxml", "version": "1"}       # bump when the docx/pptx/chart rendering changes


def _rels(z: zipfile.ZipFile, part: str) -> dict[str, str]:
    """Relationship id -> target part path for one part of a package."""
    d, name = part.rsplit("/", 1) if "/" in part else ("", part)
    rp = f"{d}/_rels/{name}.rels" if d else f"_rels/{name}.rels"
    if rp not in z.namelist():
        return {}
    out = {}
    for rel in ET.fromstring(z.read(rp)):
        tgt = rel.get("Target", "")
        if rel.get("TargetMode") == "External":
            continue
        parts = (tgt.lstrip("/") if tgt.startswith("/") else f"{d}/{tgt}" if d else tgt).split("/")
        norm: list[str] = []
        for p in parts:
            if p == "..":
                norm and norm.pop()
            elif p not in ("", "."):
                norm.append(p)
        out[rel.get("Id")] = "/".join(norm)
    return out


def _chart_md(xml: bytes) -> str:
    """The data a chart shows (series, categories, cached values) as a markdown table: no model reads a chart."""
    root = ET.fromstring(xml)
    title = " ".join(t.text or "" for t in root.findall(f"{C}chart/{C}title//{A}t")).strip()

    def pts(node) -> dict[int, str]:
        if node is None:
            return {}
        return {int(pt.get("idx", 0)): (pt.findtext(f"{C}v") or "") for pt in node.iter(f"{C}pt")}

    series, cats = [], {}
    for ser in root.iter(f"{C}ser"):
        tx = ser.find(f"{C}tx")
        name = ""
        if tx is not None:
            name = " ".join(v.text or "" for v in tx.iter(f"{C}v")).strip() or (tx.findtext(f".//{A}t") or "")
        c = pts(ser.find(f"{C}cat")) or pts(ser.find(f"{C}xVal"))
        cats = cats or c
        series.append((name or f"Series {len(series) + 1}", pts(ser.find(f"{C}val")) or pts(ser.find(f"{C}yVal"))))
    if not series:
        return f"Chart: {title}" if title else ""
    idx = sorted(set(cats) | {i for _, v in series for i in v})
    rows = [["category", *[n for n, _ in series]]]
    rows += [[cats.get(i, str(i + 1)), *[v.get(i, "") for _, v in series]] for i in idx]
    return (f"Chart: {title}\n\n" if title else "Chart:\n\n") + _md_table(rows)


def _charts_in(el, z: zipfile.ZipFile, rels: dict[str, str]) -> list[str]:
    out = []
    for ch in el.iter(f"{C}chart"):
        tgt = rels.get(ch.get(f"{R}id"))
        if tgt and tgt in z.namelist():
            md = _chart_md(z.read(tgt))
            if md:
                out.append(md)
    return out


def _w_text(p) -> str:
    parts = []
    for node in p.iter():
        if node.tag == f"{W}t":
            parts.append(node.text or "")
        elif node.tag == f"{W}tab":
            parts.append("\t")
        elif node.tag in (f"{W}br", f"{W}cr"):
            parts.append("\n")
    return "".join(parts)


def render_docx(data: bytes) -> Rendition:
    z = zipfile.ZipFile(io.BytesIO(data))
    styles = {}
    if "word/styles.xml" in z.namelist():
        for s in ET.fromstring(z.read("word/styles.xml")).iter(f"{W}style"):
            nm = s.find(f"{W}name")
            styles[s.get(f"{W}styleId")] = (nm.get(f"{W}val") if nm is not None else s.get(f"{W}styleId")).lower()
    rels = _rels(z, "word/document.xml")
    body = ET.fromstring(z.read("word/document.xml")).find(f"{W}body")
    blocks, n_tables, n_charts = [], 0, 0

    def para(p) -> str:
        ppr = p.find(f"{W}pPr")
        sid = ppr.find(f"{W}pStyle").get(f"{W}val") if ppr is not None and ppr.find(f"{W}pStyle") is not None else ""
        style = styles.get(sid, sid.lower())
        text = _w_text(p).strip()
        if not text:
            return ""
        m = re.fullmatch(r"heading (\d)", style)
        if style == "title":
            return "# " + " ".join(text.split())
        if m:
            return "#" * min(6, int(m.group(1)) + (1 if _has_title else 0)) + " " + " ".join(text.split())
        numbered = ppr is not None and ppr.find(f"{W}numPr") is not None
        if numbered or style.startswith("list"):
            lvl = ppr.find(f"{W}numPr/{W}ilvl") if ppr is not None else None
            ind = int(lvl.get(f"{W}val", 0)) if lvl is not None else 0
            return "  " * ind + "- " + text
        if re.match(r"#{1,6} ", text):
            text = "\\" + text                     # body text that looks like a heading stays body text
        return text

    _has_title = any(styles.get(ps.get(f"{W}val"), "") == "title" for ps in body.iter(f"{W}pStyle"))
    for el in body:
        if el.tag == f"{W}p":
            t = para(el)
            if t:
                blocks.append(t)
            charts = _charts_in(el, z, rels)
            n_charts += len(charts)
            blocks += charts
        elif el.tag == f"{W}tbl":
            rows = [[" ".join(_w_text(p).strip() for p in tc.iter(f"{W}p")) for tc in tr.findall(f"{W}tc")]
                    for tr in el.findall(f"{W}tr")]
            md = _md_table(rows)
            if md:
                blocks.append(md)
                n_tables += 1
    text = _join_blocks(blocks)
    return Rendition(text, dict(OOXML), {"tables": n_tables, "charts": n_charts})


def _join_blocks(blocks: list[str]) -> str:
    """Blocks separated by a blank line; consecutive list items stay together."""
    out = ""
    for b in blocks:
        if out:
            prev_list = out.rsplit("\n", 1)[-1].lstrip().startswith("- ")
            out += "\n" if (prev_list and b.lstrip().startswith("- ")) else "\n\n"
        out += b
    return out


def _a_paragraphs(tx) -> list[str]:
    out = []
    for p in tx.findall(f"{A}p"):
        parts = []
        for node in p.iter():
            if node.tag == f"{A}t":
                parts.append(node.text or "")
            elif node.tag == f"{A}br":
                parts.append("\n")
        t = "".join(parts).strip()
        if t:
            out.append(t)
    return out


def render_pptx(data: bytes) -> Rendition:
    z = zipfile.ZipFile(io.BytesIO(data))
    prels = _rels(z, "ppt/presentation.xml")
    pres = ET.fromstring(z.read("ppt/presentation.xml"))
    order = [prels[s.get(f"{R}id")] for s in pres.iter(f"{P}sldId") if s.get(f"{R}id") in prels]
    out, n_charts, n_notes = [], 0, 0
    for n, part in enumerate(order, start=1):
        if part not in z.namelist():
            continue
        rels = _rels(z, part)
        tree = ET.fromstring(z.read(part)).find(f"{P}cSld/{P}spTree")
        body: list[str] = []
        title = _pptx_shapes(tree, z, rels, body) if tree is not None else ""
        n_charts += sum(b.startswith("Chart") for b in body)
        sec = [f"## Slide {n}" + (f": {title}" if title else "")] + body
        notes_part = next((t for t in rels.values() if "notesSlide" in t), None)
        if notes_part and notes_part in z.namelist():
            ntree = ET.fromstring(z.read(notes_part))
            texts = []
            for sh in ntree.iter(f"{P}sp"):
                ph = sh.find(f"{P}nvSpPr/{P}nvPr/{P}ph")
                tx = sh.find(f"{P}txBody")
                if ph is not None and ph.get("type") == "body" and tx is not None:
                    texts += _a_paragraphs(tx)
            if texts:
                sec += ["### Notes", "\n".join(_escape_heading(t) for t in texts)]
                n_notes += 1
        out.append("\n\n".join(sec))
    return Rendition("\n\n".join(out), dict(OOXML), {"slides": len(order), "charts": n_charts, "notes": n_notes})


def _pptx_shapes(node, z: zipfile.ZipFile, rels: dict[str, str], body: list[str]) -> str:
    """Append the text, tables and charts of a slide's shapes to `body` in document order; return its title."""
    title = ""
    for sh in node:
        if sh.tag == f"{P}grpSp":
            t = _pptx_shapes(sh, z, rels, body)
            title = title or t
        elif sh.tag == f"{P}sp":
            ph = sh.find(f"{P}nvSpPr/{P}nvPr/{P}ph")
            tx = sh.find(f"{P}txBody")
            paras = _a_paragraphs(tx) if tx is not None else []
            if ph is not None and ph.get("type") in ("title", "ctrTitle") and not title:
                title = " ".join(" ".join(paras).split())
            elif paras:
                body.append("\n".join(_escape_heading(t) for t in paras))
        elif sh.tag == f"{P}graphicFrame":
            tbl = sh.find(f".//{A}tbl")
            if tbl is not None:
                rows = [[" ".join(_a_paragraphs(tc.find(f"{A}txBody"))) if tc.find(f"{A}txBody") is not None else ""
                         for tc in tr.findall(f"{A}tc")] for tr in tbl.findall(f"{A}tr")]
                md = _md_table(rows)
                if md:
                    body.append(md)
            body.extend(_charts_in(sh, z, rels))
    return title


def _escape_heading(t: str) -> str:
    return "\\" + t if re.match(r"#{1,6} ", t) else t


# ---- HTML -------------------------------------------------------------------------------------------------------

class _Html(HTMLParser):
    SKIP = frozenset({"script", "style", "noscript", "head", "template", "svg", "iframe"})
    BLOCK = frozenset({"p", "div", "section", "article", "header", "footer", "main", "aside", "nav", "blockquote", "figure",
             "figcaption", "form", "ul", "ol", "dl", "dt", "dd", "hr", "address"})

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks: list[str] = []
        self.cur: list[str] = []
        self.skip = 0
        self.prefix = ""
        self.pre = 0
        self.table: list[list[str]] | None = None
        self.cell: list[str] | None = None

    def flush(self):
        text = "".join(self.cur)
        self.cur = []
        if self.pre:
            text = text.strip("\n")
        else:
            text = "\n".join(" ".join(ln.split()) for ln in text.split("\n")).strip()
        if text:
            if not self.prefix and re.match(r"#{1,6} ", text):
                text = "\\" + text
            self.blocks.append(self.prefix + text)
        self.prefix = ""

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
            return
        if self.skip:
            return
        if tag == "table":
            self.flush()
            self.table = []
        elif tag == "tr" and self.table is not None:
            self.table.append([])
        elif tag in ("td", "th") and self.table is not None:
            self.cell = []
        elif re.fullmatch(r"h[1-6]", tag):
            self.flush()
            self.prefix = "#" * int(tag[1]) + " "
        elif tag == "li":
            self.flush()
            self.prefix = "- "
        elif tag == "br":
            (self.cell if self.cell is not None else self.cur).append("\n")
        elif tag == "pre":
            self.flush()
            self.pre += 1
        elif tag in self.BLOCK:
            self.flush()

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
            return
        if self.skip:
            return
        if tag in ("td", "th") and self.cell is not None and self.table is not None:
            if not self.table:
                self.table.append([])
            self.table[-1].append(" ".join("".join(self.cell).split()))
            self.cell = None
        elif tag == "table" and self.table is not None:
            md = _md_table(self.table)
            self.table = None
            if md:
                self.blocks.append(md)
        elif tag == "pre":
            self.flush()
            self.pre = max(0, self.pre - 1)
        elif re.fullmatch(r"h[1-6]", tag) or tag == "li" or tag in self.BLOCK:
            self.flush()

    def handle_data(self, data):
        if self.skip:
            return
        if self.cell is not None:
            self.cell.append(data)
        elif self.table is None:
            self.cur.append(data)


def html_to_markdown(html: str) -> str:
    h = _Html()
    h.feed(html)
    h.close()
    h.flush()
    return _join_blocks(h.blocks)


def render_html(data: bytes) -> Rendition:
    text = data.decode("utf-8", errors="replace")
    return Rendition(html_to_markdown(text), {"name": "owler-html", "version": "1"}, {})


# ---- email ------------------------------------------------------------------------------------------------------

EMAIL = {"name": "owler-email", "version": "1"}
HEADERS = ("Message-ID", "Date", "From", "To", "Cc", "In-Reply-To")


def _messages(data: bytes) -> list:
    import email
    import mailbox
    from email import policy
    if data.startswith(b"From "):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "box.mbox"
            p.write_bytes(data)
            box = mailbox.mbox(str(p), factory=None, create=False)
            msgs = [email.message_from_bytes(m.as_bytes(), policy=policy.default) for m in box]
            box.close()
        return msgs
    return [email.message_from_bytes(data, policy=policy.default)]


def _one_line(v) -> str:
    return " ".join(str(v).split()) if v is not None else ""


def render_email(data: bytes) -> Rendition:
    out, n_att = [], 0
    msgs = _messages(data)
    for m in msgs:
        subject = _one_line(m.get("Subject")) or "(no subject)"
        head = [f"# {subject}", ""]
        for h in HEADERS:
            v = _one_line(m.get(h))
            if v:
                head.append(f"{h}: {v}")
        body = ""
        part = m.get_body(preferencelist=("plain", "html"))
        if part is not None:
            try:
                content = part.get_content()
            except (LookupError, UnicodeError):
                content = part.get_payload(decode=True).decode("utf-8", errors="replace")
            body = html_to_markdown(content) if part.get_content_type() == "text/html" else _clean(content)
            body = "\n".join(_escape_heading(ln) for ln in body.split("\n")).strip()
        atts = [f"{a.get_filename()} ({a.get_content_type()})" for a in m.iter_attachments() if a.get_filename()]
        n_att += len(atts)
        block = "\n".join(head)
        if body:
            block += "\n\n" + body
        if atts:
            block += "\n\nAttachments: " + "; ".join(atts)
        out.append(block)
    return Rendition("\n\n".join(out), dict(EMAIL), {"messages": len(msgs), "attachments": n_att})


@dataclass
class EmailFact:
    message: str                 # Message-ID without angle brackets
    predicate: str
    value: str
    quote: str
    pos: int
    cls: str | None = None       # class of an entity value: Correspondent or Message


_ADDR = re.compile(r"[^\s<>@,;\"]+@[^\s<>@,;\"]+")


def email_facts(text: str) -> list[EmailFact]:
    """Header facts of a rendered email: who sent it, to whom, when, its subject, what it answers, its attachments.
    Only the header block right under each `# <subject>` line is read (body lines that look like headings were
    escaped by the renderer), and each fact quotes one verbatim line of the rendition."""
    from email.utils import getaddresses, parsedate_to_datetime
    out: list[EmailFact] = []
    lines, pos = [], 0
    for ln in text.split("\n"):
        lines.append((pos, ln))
        pos += len(ln) + 1
    i = 0
    while i < len(lines):
        p0, ln = lines[i]
        if not ln.startswith("# "):
            i += 1
            continue
        subject_line, subj_pos = ln, p0
        hdr: dict[str, tuple[int, str]] = {}
        j = i + 2
        while j < len(lines) and lines[j][1]:
            p, h = lines[j]
            if ":" in h:
                hdr[h.split(":", 1)[0]] = (p, h)
            j += 1
        k = j
        while k < len(lines) and not lines[k][1].startswith("# "):
            if lines[k][1].startswith("Attachments: "):
                hdr["Attachments"] = lines[k]
            k += 1
        if "Message-ID" in hdr:
            mid = hdr["Message-ID"][1].split(":", 1)[1].strip().strip("<>")
            if _ADDR.fullmatch(mid):
                subj = subject_line[2:]
                if subj != "(no subject)":
                    out.append(EmailFact(mid, "subject", subj, subj, subj_pos + 2))
                for h, pred in (("From", "sentBy"), ("To", "sentTo"), ("Cc", "copiedTo")):
                    if h in hdr:
                        p, line = hdr[h]
                        for name, addr in getaddresses([line.split(":", 1)[1]]):
                            if _ADDR.fullmatch(addr):
                                out.append(EmailFact(mid, pred, addr.lower(), line, p, "Correspondent"))
                                if name.strip():
                                    out.append(EmailFact(addr.lower(), "displayName", name.strip(), line, p,
                                                         "Correspondent"))
                if "Date" in hdr:
                    p, line = hdr["Date"]
                    try:
                        when = parsedate_to_datetime(line.split(":", 1)[1].strip())
                        out.append(EmailFact(mid, "sentOn", when.isoformat(), line, p))
                    except (TypeError, ValueError):
                        pass
                if "In-Reply-To" in hdr:
                    p, line = hdr["In-Reply-To"]
                    ref = line.split(":", 1)[1].strip().split()[0].strip("<>") if line.split(":", 1)[1].strip() else ""
                    if _ADDR.fullmatch(ref):
                        out.append(EmailFact(mid, "inReplyTo", ref, line, p, "Message"))
                if "Attachments" in hdr:
                    p, line = hdr["Attachments"]
                    for a in line[len("Attachments: "):].split("; "):
                        name = re.sub(r" \([^()]*\)$", "", a).strip()
                        if name:
                            out.append(EmailFact(mid, "attachment", name, line, p))
        i = k
    return out


# ---- subtitles and audio ----------------------------------------------------------------------------------------

_TS = re.compile(r"(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{1,3})")
_CUE = re.compile(r"^\[(\d\d:\d\d:\d\d\.\d{3}) --> (\d\d:\d\d:\d\d\.\d{3})\] ", re.MULTILINE)


def _ts(s: str) -> str:
    m = _TS.search(s)
    h, mi, se, ms = (int(m.group(1) or 0), int(m.group(2)), int(m.group(3)), int(m.group(4).ljust(3, "0")))
    return f"{h:02d}:{mi:02d}:{se:02d}.{ms:03d}"


def _fmt_seconds(t: float) -> str:
    ms = round(t * 1000)
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d}.{ms % 1000:03d}"


def _cue_line(t0: str, t1: str, text: str) -> str:
    return f"[{t0} --> {t1}] {' '.join(text.split())}"


def render_subtitles(data: bytes) -> Rendition:
    text = data.decode("utf-8", errors="replace").lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    cues = []
    for block in re.split(r"\n\s*\n", text):
        lines = [ln for ln in block.split("\n") if ln.strip()]
        k = next((i for i, ln in enumerate(lines) if "-->" in ln), None)
        if k is None:
            continue
        a, b = lines[k].split("-->", 1)
        body = " ".join(lines[k + 1:])
        body = re.sub(r"<v(?:\.[\w.]+)?\s+([^>]+)>", r"\1: ", body)          # <v Speaker> -> "Speaker: "
        body = re.sub(r"</?[^>]+>|\{\\[^}]*\}", "", body)                    # other tags and SSA overrides
        if body.strip():
            cues.append(_cue_line(_ts(a), _ts(b.split()[0]), body))
    return Rendition("\n".join(cues), {"name": "owler-subtitles", "version": "1"}, {"cues": len(cues)})


def render_audio(data: bytes, transcriber, suffix: str = "") -> Rendition:
    """ffmpeg -> 16 kHz mono WAV -> the profile's `transcriber` (kind `whisper`): greedy decoding, temperature 0."""
    if transcriber is None:
        raise MissingConverter("format 'audio' needs a `transcriber` role (kind whisper) in the models profile")
    ff = _program("ffmpeg", "format 'audio'")
    with tempfile.TemporaryDirectory() as d:
        src, wav = Path(d) / f"in{suffix or '.bin'}", Path(d) / "audio.wav"
        src.write_bytes(data)
        r = subprocess.run([ff, "-nostdin", "-loglevel", "error", "-i", str(src), "-vn", "-ac", "1", "-ar", "16000",
                            "-f", "wav", str(wav)], capture_output=True, check=False)
        if r.returncode != 0:
            raise RuntimeError(f"ffmpeg could not read the file: {r.stderr.decode(errors='replace')[:200]}")
        segs, backend = _transcribe(wav, transcriber)
    lines = [_cue_line(_fmt_seconds(a), _fmt_seconds(b), t) for a, b, t in segs if t.strip()]
    conv = {"name": backend, "version": _version(backend.replace("_", "-")), "model": transcriber.model,
            "language": transcriber.language, "temperature": 0}
    return Rendition("\n".join(lines), conv, {"segments": len(lines)})


def _transcribe(wav: Path, spec) -> tuple[list[tuple[float, float, str]], str]:
    import importlib.util
    lang = spec.language
    if importlib.util.find_spec("mlx_whisper"):
        import mlx_whisper
        res = mlx_whisper.transcribe(str(wav), path_or_hf_repo=spec.path or spec.model, temperature=0.0,
                                     condition_on_previous_text=False, language=lang)
        return [(s["start"], s["end"], s["text"]) for s in res["segments"]], "mlx_whisper"
    if importlib.util.find_spec("faster_whisper"):
        from faster_whisper import WhisperModel
        m = WhisperModel(spec.path or spec.model, device="cpu" if spec.device in ("auto", "mps") else spec.device)
        segs, _ = m.transcribe(str(wav), temperature=0.0, beam_size=1, condition_on_previous_text=False,
                               language=lang)
        return [(s.start, s.end, s.text) for s in segs], "faster_whisper"
    raise MissingConverter("format 'audio' needs mlx-whisper (Apple Silicon) or faster-whisper: "
                           "uv tool install 'owler[asr]'")


# ---- dispatch ---------------------------------------------------------------------------------------------------

def render(fmt: str, data: bytes, spec=None, suffix: str = "", transcriber=None) -> Rendition:
    """The text rendition of `data` for a source of format `fmt`; `spec` is the SourceDef (options)."""
    ocr = getattr(spec, "ocr", None)
    if fmt == "pdf":
        return render_pdf(data, ocr)
    if fmt == "image":
        return render_image(data, ocr, suffix)
    if fmt == "xlsx":
        return render_xlsx(data, getattr(spec, "sheets", None), getattr(spec, "header_row", 1) or 1)
    if fmt == "docx":
        return render_docx(data)
    if fmt == "pptx":
        return render_pptx(data)
    if fmt == "html":
        return render_html(data)
    if fmt == "email":
        return render_email(data)
    if fmt == "subtitles":
        return render_subtitles(data)
    if fmt == "audio":
        return render_audio(data, transcriber, suffix)
    raise ValueError(f"format {fmt!r} has no converter")


# ---- chunk locators ---------------------------------------------------------------------------------------------

def _split_lines(text: str, a: int, b: int, limit: int) -> list[tuple[int, int]]:
    """A span longer than twice `limit` (a page with no blank lines: a calendar, a form) cut at line breaks."""
    if b - a <= 2 * limit:
        return [(a, b)]
    out, cur = [], a
    for m in re.finditer(r"\n", text[a:b]):
        cut = a + m.end()
        if cut - cur >= limit:
            out.append((cur, cut))
            cur = cut
    if cur < b:
        out.append((cur, b))
    return out


def paged_chunks(text: str, group, limit: int = 1500) -> list[tuple[str, dict]]:
    out, pos = [], 0
    for n, page in enumerate(text.split("\f"), start=1):
        for a, b in (s for a0, b0 in group(text, pos, pos + len(page), limit) for s in _split_lines(text, a0, b0, limit)):
            if text[a:b].strip():
                out.append((text[a:b], {"type": "span", "start": a, "end": b, "page": n}))
        pos += len(page) + 1
    return out


def timed_chunks(text: str, limit: int = 1200) -> list[tuple[str, dict]]:
    out, cues = [], list(_CUE.finditer(text))
    i = 0
    while i < len(cues):
        a = cues[i].start()
        j = i
        while j + 1 < len(cues) and cues[j + 1].start() - a < limit:
            j += 1
        end = cues[j + 1].start() - 1 if j + 1 < len(cues) else len(text)
        out.append((text[a:end], {"type": "span", "start": a, "end": end, "t0": cues[i].group(1),
                                  "t1": cues[j].group(2)}))
        i = j + 1
    return out


_SLIDE = re.compile(r"^## Slide (\d+)", re.MULTILINE)


def slide_of(text: str, start: int) -> int | None:
    n = None
    for m in _SLIDE.finditer(text):
        if m.start() > start:
            break
        n = int(m.group(1))
    return n


def location(locator: dict, anchor: dict | None = None, quote: str = "") -> str | None:
    """A human pointer for evidence from a rendered file: `page 3`, `Owners!row 12, column team_id`, `slide 4`,
    `00:01:02.000-00:01:09.500`. None for other locators."""
    if "page" in locator:
        return f"page {locator['page']}"
    if "sheet" in locator:
        col = re.match(r'"([^"]+)": ', quote or "")
        return f"{locator['sheet']}!row {locator['row']}" + (f", column {col.group(1)}" if col else "")
    if "slide" in locator:
        return f"slide {locator['slide']}"
    if "t0" in locator:
        return f"{locator['t0']}-{locator['t1']}"
    return None


# ---- routing ----------------------------------------------------------------------------------------------------

def route_files(schema, files: list, root: Path | str | None = None) -> tuple[dict[str, list], list[dict]]:
    """Source kind of each file (decision 111): the schema's `route:` globs first (on the path relative to `root`,
    then the bare name), else the only source kind whose format the file's bytes or extension show. Files that
    match nothing, or a format several kinds share, are returned with the reason, never guessed. A file may also be
    an object read from a bucket (decision 112), with `root` the prefix URL it was listed under."""
    from fnmatch import fnmatch
    by_kind: dict[str, list[Path]] = {}
    skipped: list[dict] = []
    by_fmt: dict[str, list[str]] = {}
    for k, s in schema.sources.items():
        by_fmt.setdefault(s.format, []).append(k)
    for f in files:
        if isinstance(f, Path):
            name, label = f.name, str(f)
            rel = str(f.relative_to(root)) if isinstance(root, Path) and f.is_relative_to(root) else name
        else:                                            # a blobs.Blob
            name, label = f.name, f.url
            rel = f.url[len(root):] if isinstance(root, str) and f.url.startswith(root) else name
        kind = next((k for pat, k in schema.route.items() if fnmatch(rel, pat) or fnmatch(name, pat)), None)
        if kind is None:
            fmt = detect(f) if isinstance(f, Path) else detect(Path(name), data=f.data)
            kinds = by_fmt.get(fmt or "", [])
            if len(kinds) == 1:
                kind = kinds[0]
            else:
                why = (f"no source kind has format {fmt!r}" if fmt and not kinds
                       else f"format {fmt!r} is shared by {kinds}: add a route: entry" if fmt
                       else "unknown file type")
                skipped.append({"file": label, "format": fmt, "reason": why})
                continue
        by_kind.setdefault(kind, []).append(f)
    return by_kind, skipped


def available(transcriber=None) -> dict[str, str | None]:
    """Format -> None when its converter is ready here, else what is missing (for `owler doctor`)."""
    import importlib.util
    has = {m: importlib.util.find_spec(m) is not None for m in ("pypdfium2", "openpyxl", "mlx_whisper", "faster_whisper")}
    docs = "owler[docs]"
    out: dict[str, str | None] = dict.fromkeys(("docx", "pptx", "html", "email", "subtitles"))
    out["pdf"] = None if has["pypdfium2"] else docs
    out["xlsx"] = None if has["openpyxl"] else docs
    out["image"] = None if shutil.which("tesseract") else "the tesseract program"
    miss = [w for w, ok in (("the ffmpeg program", shutil.which("ffmpeg")),
                            ("owler[asr]", has["mlx_whisper"] or has["faster_whisper"]),
                            ("a transcriber role in the models profile", transcriber)) if not ok]
    out["audio"] = ", ".join(miss) or None
    return out
