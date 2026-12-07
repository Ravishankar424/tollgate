"""Build a clean, light-mode engineering pitch deck in PPTX and PDF formats."""

from __future__ import annotations

import html
import os
import subprocess
import tempfile
import zipfile
from pathlib import Path
from typing import Dict, List
from xml.sax.saxutils import escape

OUT_DIR = Path(__file__).resolve().parent
EDGE_EXE = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")

SLIDES: List[Dict[str, object]] = [
    {
        "kicker": "HOMINGO HACKATHON · EDITION 01 · TRACK: AGENTS (A1)",
        "title": "tollgate",
        "subtitle": "A capability broker and spend proxy built for AI agents instead of human UIs.",
        "bullets": [
            "Problem Statement A1: Software built for agents",
            "Author: Ravishankar Kushwaha (Team NIRVYTH · Pass HK26-Q9VVHW)",
            "Replaces static API keys and human checkout screens with signed, scoped Leases",
            "Zero external runtime dependencies (Python 3.10+ stdlib + SQLite WAL)",
        ],
        "note": "Action is easy. Bounded authority and verifiable receipts are the hard part.",
    },
    {
        "kicker": "01 · THE PROBLEM",
        "title": "Software assumes a human is holding the keyboard",
        "subtitle": "Agents forced onto human tools fail in two predictable ways:",
        "bullets": [
            "1. Fragile UI automation: agents break on login screens, multi-step forms, and checkout pages.",
            "2. Over-privileged API keys: handing an agent a root key leaves your budget at the mercy of a prompt.",
            "Prompt instructions are not access control: prompt injection or retry loops can still double-spend.",
            "Teams lack a clean pause/resume protocol when an agent hits a high-stakes action.",
        ],
        "note": "Target: make agents first-class software callers with hard, enforceable guardrails.",
    },
    {
        "kicker": "02 · WHAT TOLLGATE DOES",
        "title": "Scoped leases, machine manifests, and atomic spend limits",
        "subtitle": "Every tool call passes through a local proxy before touching an upstream API.",
        "bullets": [
            "Signed Leases (tg1.<claims>.<hmac>): bind allowed tools, TTL, spend cap, and vendor allowlists.",
            "Agent-first Discovery (GET /v1/manifest): agents fetch exact JSON schemas and remaining budget.",
            "Atomic Budget Ledger: SQLite BEGIN IMMEDIATE reserves funds pre-call and refunds on upstream error.",
            "Deterministic Human Holds: calls above threshold return 202 approval_required with a hold_id.",
        ],
        "note": "The agent never sees raw upstream credentials — only its lease token and manifest.",
    },
    {
        "kicker": "03 · REQUEST LIFECYCLE",
        "title": "How POST /v1/invoke processes an agent call",
        "subtitle": "Idempotent execution from discovery to chained cryptographic receipt:",
        "bullets": [
            "1. Auth & Kill Switch: verify HMAC signature, expiry, and revocation flag in SQLite.",
            "2. Schema & Rule Check: reject unknown fields, blocked vendors, excess qty, or untrusted domains.",
            "3. Approval Gate: if cost > approval_above_cents (or tool is flagged), park call in hold queue.",
            "4. Reserve -> Run -> Settle: reserve estimated cost, run tool, settle actual cost, write SHA-256 receipt.",
        ],
        "note": "Retrying with the same Idempotency-Key after operator approval completes without double-charging.",
    },
    {
        "kicker": "04 · SAFETY & EDGE CASES",
        "title": "Built for the failure modes that break agent demos",
        "subtitle": "Tested explicitly against concurrency, prompt injection, and log tampering:",
        "bullets": [
            "Concurrent Double-Spend: 4 parallel threads racing for 1 remaining unit -> 1 succeeds (200), 3 fail (402).",
            "Prompt-Injected Vendor: blocked before upstream execution (403) with a logged policy receipt.",
            "Upstream Crash Rollback: failed tool calls automatically release reserved budget back to the lease.",
            "Tamper-Evident Audit Log: every receipt hashes prev_hash + payload; tollgate verify-log detects edits.",
        ],
        "note": "8/8 automated unit, concurrency, tamper, and HTTP round-trip tests pass in 0.04s.",
    },
    {
        "kicker": "05 · WORKING IMPLEMENTATION",
        "title": "Live operator console + autonomous procurement agent",
        "subtitle": "Everything runs locally out of the box with zero API keys required:",
        "bullets": [
            "tollgate serve: starts the HTTP broker (/v1/manifest, /v1/invoke) and web operator console.",
            "Sandbox Upstream: realistic stateful catalog, purchase order, refund, and notification backend.",
            "Demo Agent: runs routine restock ($14), high-value hold ($32 -> approve -> resume), and attack block.",
            "Optional LLM Planner: supports any OpenAI-compatible endpoint when OPENAI_API_KEY is set.",
        ],
        "note": "CLI command: python -m tollgate demo | python -m tollgate verify-log",
    },
    {
        "kicker": "06 · ROADMAP",
        "title": "Where this goes next",
        "subtitle": "Clean primitives ready to sit in front of real production connectors:",
        "bullets": [
            "Asymmetric Ed25519 leases so external microservices can verify agent tokens offline.",
            "Drop-in MCP (Model Context Protocol) adapter wrapping any existing MCP server with spend caps.",
            "Pluggable upstream adapters for Stripe test-mode, GitHub, Slack webhooks, and cloud sandboxes.",
            "Repository: MIT-licensed, documented, and ready for review.",
        ],
        "note": "Team NIRVYTH · Homingo Hackathon Edition 01 · Track: Agents",
    },
]


def _render_html() -> str:
    pages = []
    total = len(SLIDES)
    for idx, s in enumerate(SLIDES, 1):
        bullets_html = "".join(f"<li>{html.escape(b)}</li>" for b in s["bullets"])  # type: ignore[arg-type]
        pages.append(
            f"""
            <section class="slide">
              <div class="top-row">
                <span class="kicker">{html.escape(str(s['kicker']))}</span>
                <span class="page-num">{idx:02d} / {total:02d}</span>
              </div>
              <h1>{html.escape(str(s['title']))}</h1>
              <p class="subtitle">{html.escape(str(s['subtitle']))}</p>
              <div class="card">
                <ul>{bullets_html}</ul>
              </div>
              <div class="footer">
                <span class="note">{html.escape(str(s['note']))}</span>
                <span class="brand">tollgate · Team NIRVYTH</span>
              </div>
            </section>
            """
        )
    return f"""<!doctype html>
<html>
<head>
<meta charset="utf-8">
<style>
  @page {{ size: 13.333in 7.5in; margin: 0; }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
    background: #f6f6f3;
    color: #171715;
  }}
  .slide {{
    width: 13.333in;
    height: 7.5in;
    padding: 0.65in 0.8in 0.55in;
    display: flex;
    flex-direction: column;
    page-break-after: always;
    background: #f6f6f3;
  }}
  .slide:last-child {{ page-break-after: auto; }}
  .top-row {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    border-bottom: 1px solid #dcdcd6;
    padding-bottom: 12px;
    margin-bottom: 28px;
  }}
  .kicker {{
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    font-size: 13px;
    letter-spacing: 0.06em;
    color: #1d4ed8;
    font-weight: 600;
  }}
  .page-num {{
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    font-size: 13px;
    color: #61615b;
  }}
  h1 {{
    margin: 0 0 12px;
    font-size: 40px;
    line-height: 1.12;
    letter-spacing: -0.02em;
    color: #171715;
  }}
  .subtitle {{
    margin: 0 0 28px;
    font-size: 20px;
    color: #4a4a44;
    line-height: 1.35;
  }}
  .card {{
    flex: 1;
    background: #ffffff;
    border: 1px solid #dcdcd6;
    border-radius: 8px;
    padding: 28px 34px;
    display: flex;
    align-items: center;
  }}
  ul {{
    margin: 0;
    padding-left: 24px;
    width: 100%;
  }}
  li {{
    font-size: 20px;
    line-height: 1.5;
    margin-bottom: 16px;
    color: #1f1f1c;
  }}
  li:last-child {{ margin-bottom: 0; }}
  .footer {{
    margin-top: 22px;
    padding-top: 12px;
    border-top: 1px solid #dcdcd6;
    display: flex;
    justify-content: space-between;
    font-size: 14px;
    color: #5c5c56;
  }}
  .brand {{
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    font-weight: 600;
    color: #171715;
  }}
</style>
</head>
<body>
{''.join(pages)}
</body>
</html>"""


def build_pdf(pdf_path: Path) -> bool:
    if not EDGE_EXE.exists():
        return False
    html_str = _render_html()
    with tempfile.TemporaryDirectory() as tmp:
        html_file = Path(tmp) / "deck.html"
        html_file.write_text(html_str, encoding="utf-8")
        cmd = [
            str(EDGE_EXE),
            "--headless",
            "--disable-gpu",
            "--no-sandbox",
            "--print-to-pdf-no-header",
            f"--print-to-pdf={pdf_path}",
            html_file.as_uri(),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=45)
        return res.returncode == 0 and pdf_path.exists() and pdf_path.stat().st_size > 1000


def _slide_xml(slide: Dict[str, object], idx: int, total: int) -> str:
    kicker = escape(str(slide["kicker"]))
    title = escape(str(slide["title"]))
    subtitle = escape(str(slide["subtitle"]))
    note = escape(str(slide["note"]))
    bullets = [escape(str(b)) for b in slide["bullets"]]  # type: ignore[attr-defined]

    bullet_paras = "\n".join(
        f"""<a:p>
          <a:pPr marL="274320" indent="-274320" spAft="12000">
            <a:buChar char="•"/>
          </a:pPr>
          <a:r><a:rPr lang="en-US" sz="1800"><a:solidFill><a:srgbClr val="1F1F1C"/></a:solidFill></a:rPr><a:t>{b}</a:t></a:r>
        </a:p>"""
        for b in bullets
    )

    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:sld xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
       xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
       xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">
  <p:cSld>
    <p:bg><p:bgPr><a:solidFill><a:srgbClr val="F6F6F3"/></a:solidFill><a:effectLst/></p:bgPr></p:bg>
    <p:spTree>
      <p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>
      <p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>

      <p:sp>
        <p:nvSpPr><p:cNvPr id="2" name="Kicker"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>
        <p:spPr><a:xfrm><a:off x="685800" y="457200"/><a:ext cx="9144000" cy="320040"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>
        <p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:r><a:rPr lang="en-US" sz="1100" b="1"><a:solidFill><a:srgbClr val="1D4ED8"/></a:solidFill></a:rPr><a:t>{kicker}</a:t></a:r></a:p></p:txBody>
      </p:sp>

      <p:sp>
        <p:nvSpPr><p:cNvPr id="3" name="PageNum"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>
        <p:spPr><a:xfrm><a:off x="10287000" y="457200"/><a:ext cx="1219200" cy="320040"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>
        <p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:pPr algn="r"/><a:r><a:rPr lang="en-US" sz="1100"><a:solidFill><a:srgbClr val="61615B"/></a:solidFill></a:rPr><a:t>{idx:02d} / {total:02d}</a:t></a:r></p:p></p:txBody>
      </p:sp>

      <p:sp>
        <p:nvSpPr><p:cNvPr id="4" name="Title"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>
        <p:spPr><a:xfrm><a:off x="685800" y="868680"/><a:ext cx="10820400" cy="685800"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>
        <p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:r><a:rPr lang="en-US" sz="3000" b="1"><a:solidFill><a:srgbClr val="171715"/></a:solidFill></a:rPr><a:t>{title}</a:t></a:r></a:p></p:txBody>
      </p:sp>

      <p:sp>
        <p:nvSpPr><p:cNvPr id="5" name="Subtitle"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>
        <p:spPr><a:xfrm><a:off x="685800" y="1554480"/><a:ext cx="10820400" cy="457200"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>
        <p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:r><a:rPr lang="en-US" sz="1600"><a:solidFill><a:srgbClr val="4A4A44"/></a:solidFill></a:rPr><a:t>{subtitle}</a:t></a:r></a:p></p:txBody>
      </p:sp>

      <p:sp>
        <p:nvSpPr><p:cNvPr id="6" name="Card"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>
        <p:spPr>
          <a:xfrm><a:off x="685800" y="2148840"/><a:ext cx="10820400" cy="3657600"/></a:xfrm>
          <a:prstGeom prst="roundRect"><a:avLst><a:gd name="adj" fmla="val 1500"/></a:avLst></a:prstGeom>
          <a:solidFill><a:srgbClr val="FFFFFF"/></a:solidFill>
          <a:ln w="12700"><a:solidFill><a:srgbClr val="DCDCD6"/></a:solidFill></a:ln>
        </p:spPr>
        <p:txBody>
          <a:bodyPr anchor="ctr" lIns="365760" rIns="365760" tIns="228600" bIns="228600"/>
          <a:lstStyle/>
          {bullet_paras}
        </p:txBody>
      </p:sp>

      <p:sp>
        <p:nvSpPr><p:cNvPr id="7" name="Footer"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>
        <p:spPr><a:xfrm><a:off x="685800" y="6126480"/><a:ext cx="10820400" cy="365760"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>
        <p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:r><a:rPr lang="en-US" sz="1150"><a:solidFill><a:srgbClr val="5C5C56"/></a:solidFill></a:rPr><a:t>{note}  |  tollgate · Team NIRVYTH</a:t></a:r></a:p></p:txBody>
      </p:sp>
    </p:spTree>
  </p:cSld>
  <p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>
</p:sld>"""


def build_pptx(pptx_path: Path) -> None:
    """Create a valid 16:9 OOXML presentation using only the Python standard library."""
    n = len(SLIDES)
    slide_overrides = "\n".join(
        f'  <Override PartName="/ppt/slides/slide{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>'
        for i in range(1, n + 1)
    )
    content_types = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>
  <Override PartName="/ppt/slideMasters/slideMaster1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"/>
  <Override PartName="/ppt/slideLayouts/slideLayout1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>
  <Override PartName="/ppt/theme/theme1.xml" ContentType="application/vnd.openxmlformats-officedocument.theme+xml"/>
{slide_overrides}
</Types>"""

    root_rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="ppt/presentation.xml"/>
</Relationships>"""

    sld_id_list = "\n".join(
        f'    <p:sldId id="{255 + i}" r:id="rId{i + 1}"/>' for i in range(1, n + 1)
    )
    presentation_xml = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:presentation xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
                xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
                xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">
  <p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst>
  <p:sldIdLst>
{sld_id_list}
  </p:sldIdLst>
  <p:sldSz cx="12192000" cy="6858000"/>
  <p:notesSz cx="6858000" cy="9144000"/>
</p:presentation>"""

    pres_rels_items = [
        '  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" Target="slideMasters/slideMaster1.xml"/>'
    ] + [
        f'  <Relationship Id="rId{i + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide{i}.xml"/>'
        for i in range(1, n + 1)
    ]
    pres_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
        + "\n".join(pres_rels_items)
        + "\n</Relationships>"
    )

    slide_rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout1.xml"/>
</Relationships>"""

    master_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:sldMaster xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
             xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
             xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">
  <p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/></p:spTree></p:cSld>
  <p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/>
  <p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/></p:sldLayoutIdLst>
</p:sldMaster>"""

    master_rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout1.xml"/>
  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme" Target="../theme/theme1.xml"/>
</Relationships>"""

    layout_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:sldLayout xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
             xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
             xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" type="blank">
  <p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/></p:spTree></p:cSld>
  <p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>
</p:sldLayout>"""

    layout_rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" Target="../slideMasters/slideMaster1.xml"/>
</Relationships>"""

    theme_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" name="TollgateLight">
  <a:themeElements>
    <a:clrScheme name="TollgateLight">
      <a:dk1><a:srgbClr val="171715"/></a:dk1><a:lt1><a:srgbClr val="F6F6F3"/></a:lt1>
      <a:dk2><a:srgbClr val="4A4A44"/></a:dk2><a:lt2><a:srgbClr val="FFFFFF"/></a:lt2>
      <a:accent1><a:srgbClr val="1D4ED8"/></a:accent1><a:accent2><a:srgbClr val="185C37"/></a:accent2>
      <a:accent3><a:srgbClr val="7A4F01"/></a:accent3><a:accent4><a:srgbClr val="8C2218"/></a:accent4>
      <a:accent5><a:srgbClr val="5C5C56"/></a:accent5><a:accent6><a:srgbClr val="DCDCD6"/></a:accent6>
      <a:hlink><a:srgbClr val="1D4ED8"/></a:hlink><a:folHlink><a:srgbClr val="1D4ED8"/></a:folHlink>
    </a:clrScheme>
    <a:fontScheme name="TollgateSans">
      <a:majorFont><a:latin typeface="Calibri"/><a:ea typeface=""/><a:cs typeface=""/></a:majorFont>
      <a:minorFont><a:latin typeface="Calibri"/><a:ea typeface=""/><a:cs typeface=""/></a:minorFont>
    </a:fontScheme>
    <a:fmtScheme name="TollgateFmt">
      <a:fillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:fillStyleLst>
      <a:lnStyleLst><a:ln w="9525"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln></a:lnStyleLst>
      <a:effectStyleLst><a:effectStyle><a:effectLst/></a:effectStyle></a:effectStyleLst>
      <a:bgFillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:bgFillStyleLst>
    </a:fmtScheme>
  </a:themeElements>
</a:theme>"""

    with zipfile.ZipFile(pptx_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("ppt/presentation.xml", presentation_xml)
        zf.writestr("ppt/_rels/presentation.xml.rels", pres_rels)
        zf.writestr("ppt/slideMasters/slideMaster1.xml", master_xml)
        zf.writestr("ppt/slideMasters/_rels/slideMaster1.xml.rels", master_rels)
        zf.writestr("ppt/slideLayouts/slideLayout1.xml", layout_xml)
        zf.writestr("ppt/slideLayouts/_rels/slideLayout1.xml.rels", layout_rels)
        zf.writestr("ppt/theme/theme1.xml", theme_xml)
        for i, slide in enumerate(SLIDES, 1):
            zf.writestr(f"ppt/slides/slide{i}.xml", _slide_xml(slide, i, n))
            zf.writestr(f"ppt/slides/_rels/slide{i}.xml.rels", slide_rels)


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    pptx_path = OUT_DIR / "Tollgate_PitchDeck.pptx"
    pdf_path = OUT_DIR / "Tollgate_PitchDeck.pdf"
    build_pptx(pptx_path)
    pdf_ok = build_pdf(pdf_path)
    print(f"PPTX: {pptx_path} ({pptx_path.stat().st_size} bytes)")
    if pdf_ok:
        print(f"PDF:  {pdf_path} ({pdf_path.stat().st_size} bytes)")
    else:
        print("PDF generation skipped (Edge not available in environment)")


if __name__ == "__main__":
    main()
