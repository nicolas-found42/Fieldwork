"""Dependency-free renderers shared by the laptop app and offline browser worker."""

import re
from io import BytesIO
from textwrap import wrap
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

OOXML = "http://schemas.openxmlformats.org"
OFFICE_REL = OOXML + "/officeDocument/2006/relationships"
PML = OOXML + "/presentationml/2006/main"
DRAW = OOXML + "/drawingml/2006/main"
WML = OOXML + "/wordprocessingml/2006/main"
PML_NS = f'xmlns:p="{PML}" xmlns:a="{DRAW}" xmlns:r="{OFFICE_REL}"'
PML_MIME = "application/vnd.openxmlformats-officedocument.presentationml."
XML_HEADER = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
INVALID_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
INLINE_CODE = re.compile(r"`([^`]+)`")
BOLD = re.compile(r"\*\*([^*]+)\*\*")
HEADING = re.compile(r"^(#{1,6})\s+(\S.*)")


def _text(value):
    if INVALID_XML.search(value):
        raise ValueError(
            "The draft contains a character that Office files cannot represent."
        )
    return escape(value)


def _zip(parts, content_types):
    overrides = "".join(
        f'<Override PartName="/{path}" ContentType="{mime}"/>'
        for path, mime in content_types.items()
    )
    manifest = (
        f'<Types xmlns="{OOXML}/package/2006/content-types">'
        '<Default Extension="rels" '
        'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        f"{overrides}</Types>"
    )
    result = BytesIO()
    with ZipFile(result, "w") as document:
        for name, xml in {"[Content_Types].xml": manifest, **parts}.items():
            info = ZipInfo(name, (2026, 1, 1, 0, 0, 0))
            document.writestr(info, XML_HEADER + xml, compress_type=ZIP_DEFLATED)
    return result.getvalue()


def _relationships(*entries):
    body = "".join(
        f'<Relationship Id="rId{index}" Type="{OFFICE_REL}/{kind}" Target="{target}"/>'
        for index, (kind, target) in enumerate(entries, 1)
    )
    return f'<Relationships xmlns="{OOXML}/package/2006/relationships">{body}</Relationships>'


def _document_lines(markdown):
    for line in markdown.splitlines():
        heading = HEADING.match(line)
        level, value = (len(heading[1]), heading[2]) if heading else (0, line)
        value = INLINE_CODE.sub(r"\1", BOLD.sub(r"\1", value))
        if value.startswith("- "):
            value = "• " + value[2:]
        yield level, value


def render_document(markdown):
    paragraphs = []
    for level, value in _document_lines(markdown):
        heading_format = (
            (
                '<w:b/><w:color w:val="182E2A"/><w:sz w:val="'
                + ("38" if level == 1 else "28")
                + '"/>'
            )
            if level
            else '<w:sz w:val="22"/>'
        )
        keep_next = "<w:keepNext/>" if level else ""
        after = "220" if level else "100"
        paragraphs.append(
            f'<w:p><w:pPr>{keep_next}<w:spacing w:after="{after}"/></w:pPr>'
            f'<w:r><w:rPr>{heading_format}</w:rPr><w:t xml:space="preserve">{_text(value)}</w:t></w:r></w:p>'
        )
    parts = {
        "_rels/.rels": _relationships(("officeDocument", "word/document.xml")),
        "word/document.xml": (
            f'<w:document xmlns:w="{WML}"><w:body>'
            + "".join(paragraphs)
            + '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/>'
            '<w:pgMar w:top="1080" w:right="1080" w:bottom="1080" w:left="1080" '
            'w:header="360" w:footer="360" w:gutter="0"/></w:sectPr></w:body></w:document>'
        ),
    }
    return _zip(
        parts,
        {
            "word/document.xml": "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml",
        },
    )


def _pdf_stream(lines):
    commands = [b"BT", b"54 728 Td"]
    for level, value in lines:
        point_size = 16 if level == 1 else 12 if level else 10
        font_number = 2 if level else 1
        try:
            encoded = value.encode("cp1252")
        except UnicodeEncodeError as exc:
            raise ValueError(
                "This PDF font cannot represent part of the draft. Download the Word file to preserve all characters."
            ) from exc
        commands.extend(
            [
                f"/F{font_number} {point_size} Tf".encode(),
                b"<" + encoded.hex().encode() + b"> Tj",
                b"0 -15 Td",
            ]
        )
    commands.append(b"ET")
    body = b"\n".join(commands) + b"\n"
    return f"<< /Length {len(body)} >>\nstream\n".encode() + body + b"endstream"


def render_pdf(markdown):
    lines = [
        (level, segment)
        for level, line in _document_lines(markdown)
        for segment in wrap(line, 52 if level == 1 else 66 if level else 80) or [""]
    ]
    pages = [lines[i : i + 44] for i in range(0, len(lines), 44)] or [[]]
    kids = " ".join(f"{5 + 2 * i} 0 R" for i in range(len(pages)))
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Count {len(pages)} /Kids [ {kids} ] >>".encode(),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding /WinAnsiEncoding >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier-Bold /Encoding /WinAnsiEncoding >>",
    ]
    for page in pages:
        stream_ref = len(objects) + 2
        objects.append(
            (
                "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                f"/Contents {stream_ref} 0 R /Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> >>"
            ).encode()
        )
        objects.append(_pdf_stream(page))
    document = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for number, obj in enumerate(objects, 1):
        offsets.append(len(document))
        document.extend(f"{number} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = len(document)
    document.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        document.extend(f"{offset:010d} 00000 n \n".encode())
    document.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    )
    return bytes(document)


COLOR_MAP = (
    '<p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" '
    'accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" '
    'accent6="accent6" hlink="hlink" folHlink="folHlink"/>'
)
MASTER_COLOR_MAP = "<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>"
SHAPE_GROUP = (
    '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
    '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/>'
    '<a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
)


def _slide_tree(shapes="", *, background=""):
    bg = (
        (
            f'<p:bg><p:bgPr><a:solidFill><a:srgbClr val="{background}"/></a:solidFill>'
            "<a:effectLst/></p:bgPr></p:bg>"
        )
        if background
        else ""
    )
    return f"<p:cSld>{bg}<p:spTree>{SHAPE_GROUP}{shapes}</p:spTree></p:cSld>"


def _textbox(identifier, name, lines, box, *, size, color, bold=False, ph=""):
    left, top, width, height = box
    paragraphs = (
        "".join(
            "<a:p><a:r>"
            f'<a:rPr lang="en-US" sz="{size}" b="{int(bold)}">'
            f'<a:solidFill><a:srgbClr val="{color}"/></a:solidFill></a:rPr>'
            f"<a:t>{_text(line)}</a:t></a:r></a:p>"
            for line in lines
        )
        or "<a:p/>"
    )
    placeholder = f'<p:ph type="{ph}" idx="1"/>' if ph else ""
    return (
        f'<p:sp><p:nvSpPr><p:cNvPr id="{identifier}" name="{name}"/>'
        f'<p:cNvSpPr txBox="{0 if ph else 1}"/><p:nvPr>{placeholder}</p:nvPr></p:nvSpPr>'
        f'<p:spPr><a:xfrm><a:off x="{left}" y="{top}"/><a:ext cx="{width}" cy="{height}"/></a:xfrm>'
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/><a:ln><a:noFill/></a:ln></p:spPr>'
        '<p:txBody><a:bodyPr wrap="square" lIns="0" tIns="0" rIns="0" bIns="0">'
        f"<a:normAutofit/></a:bodyPr><a:lstStyle/>{paragraphs}</p:txBody></p:sp>"
    )


def _theme():
    colors = {
        "dk1": "182E2A",
        "lt1": "FFFFFF",
        "dk2": "314644",
        "lt2": "F6F3EB",
        "accent1": "1D695D",
        "accent2": "696B3D",
        "accent3": "C96637",
        "accent4": "4A788A",
        "accent5": "806B78",
        "accent6": "9A6B4B",
        "hlink": "1C647C",
        "folHlink": "574264",
    }
    palette = "".join(
        f'<a:{name}><a:srgbClr val="{color}"/></a:{name}>'
        for name, color in colors.items()
    )
    fonts = "".join(
        f'<a:{kind}Font><a:latin typeface="Arial"/><a:ea typeface=""/><a:cs typeface=""/></a:{kind}Font>'
        for kind in ("major", "minor")
    )
    fill = '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
    return (
        f'<a:theme xmlns:a="{DRAW}" name="Fieldwork"><a:themeElements>'
        f'<a:clrScheme name="Fieldwork">{palette}</a:clrScheme>'
        f'<a:fontScheme name="Fieldwork">{fonts}</a:fontScheme>'
        f'<a:fmtScheme name="Fieldwork"><a:fillStyleLst>{fill * 3}</a:fillStyleLst>'
        f"<a:lnStyleLst>{('<a:ln>' + fill + '</a:ln>') * 3}</a:lnStyleLst>"
        f"<a:effectStyleLst>{'<a:effectStyle><a:effectLst/></a:effectStyle>' * 3}</a:effectStyleLst>"
        f"<a:bgFillStyleLst>{fill * 3}</a:bgFillStyleLst></a:fmtScheme></a:themeElements></a:theme>"
    )


def render_deck(slides, evidence):
    """Build a widescreen template with editable text and notes per slide."""
    if len(slides) > 60:
        raise ValueError(
            "This deck exceeds 60 slides. Split it into smaller decks before exporting."
        )
    source_title = "Source references"
    if evidence:
        slides = [
            *slides,
            {
                "title": source_title,
                "bullets": evidence,
                "notes": "Vault note IDs used in this draft.",
            },
        ]
    parts = {
        "_rels/.rels": _relationships(("officeDocument", "ppt/presentation.xml")),
        "ppt/presProps.xml": f"<p:presentationPr {PML_NS}/>",
        "ppt/theme/theme1.xml": _theme(),
        "ppt/slideMasters/slideMaster1.xml": (
            f"<p:sldMaster {PML_NS}>{_slide_tree()}{COLOR_MAP}"
            '<p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/></p:sldLayoutIdLst>'
            "<p:txStyles><p:titleStyle/><p:bodyStyle/><p:otherStyle/></p:txStyles></p:sldMaster>"
        ),
        "ppt/slideMasters/_rels/slideMaster1.xml.rels": _relationships(
            ("slideLayout", "../slideLayouts/slideLayout1.xml"),
            ("theme", "../theme/theme1.xml"),
        ),
        "ppt/slideLayouts/slideLayout1.xml": (
            f'<p:sldLayout {PML_NS} type="blank" preserve="1">'
            f"{_slide_tree()}{MASTER_COLOR_MAP}</p:sldLayout>"
        ),
        "ppt/slideLayouts/_rels/slideLayout1.xml.rels": _relationships(
            ("slideMaster", "../slideMasters/slideMaster1.xml")
        ),
        "ppt/notesMasters/notesMaster1.xml": (
            f"<p:notesMaster {PML_NS}>{_slide_tree()}{COLOR_MAP}<p:notesStyle/></p:notesMaster>"
        ),
        "ppt/notesMasters/_rels/notesMaster1.xml.rels": _relationships(
            ("theme", "../theme/theme1.xml")
        ),
    }
    part_types = {
        "ppt/presentation.xml": PML_MIME + "presentation.main+xml",
        "ppt/presProps.xml": PML_MIME + "presProps+xml",
        "ppt/theme/theme1.xml": "application/vnd.openxmlformats-officedocument.theme+xml",
        "ppt/slideMasters/slideMaster1.xml": PML_MIME + "slideMaster+xml",
        "ppt/slideLayouts/slideLayout1.xml": PML_MIME + "slideLayout+xml",
        "ppt/notesMasters/notesMaster1.xml": PML_MIME + "notesMaster+xml",
    }
    slide_ids = []
    relationships = [
        ("slideMaster", "slideMasters/slideMaster1.xml"),
        ("notesMaster", "notesMasters/notesMaster1.xml"),
        ("presProps", "presProps.xml"),
    ]
    for index, slide in enumerate(slides, 1):
        slide_path = f"ppt/slides/slide{index}.xml"
        notes_path = f"ppt/notesSlides/notesSlide{index}.xml"
        slide_ids.append(f'<p:sldId id="{255 + index}" r:id="rId{3 + index}"/>')
        relationships.append(("slide", f"slides/slide{index}.xml"))
        title_shape = _textbox(
            2,
            "Slide title",
            [slide["title"]],
            (650000, 570000, 10800000, 1050000),
            size=3600,
            color="182E2A",
            bold=True,
        )
        bullet_shape = _textbox(
            3,
            "Slide outline",
            ["• " + line for line in slide["bullets"]],
            (680000, 1990000, 10700000, 4320000),
            size=2300,
            color="314644",
        )
        notes_shape = _textbox(
            2,
            "Speaker notes",
            slide["notes"].splitlines(),
            (675000, 900000, 5500000, 5000000),
            size=1400,
            color="182E2A",
            ph="body",
        )
        parts[slide_path] = (
            f"<p:sld {PML_NS}>{_slide_tree(title_shape + bullet_shape, background='F6F3EB')}"
            f"{MASTER_COLOR_MAP}</p:sld>"
        )
        parts[notes_path] = (
            f"<p:notes {PML_NS}>{_slide_tree(notes_shape)}{MASTER_COLOR_MAP}</p:notes>"
        )
        parts[f"ppt/slides/_rels/slide{index}.xml.rels"] = _relationships(
            ("slideLayout", "../slideLayouts/slideLayout1.xml"),
            ("notesSlide", f"../notesSlides/notesSlide{index}.xml"),
        )
        parts[f"ppt/notesSlides/_rels/notesSlide{index}.xml.rels"] = _relationships(
            ("notesMaster", "../notesMasters/notesMaster1.xml"),
            ("slide", f"../slides/slide{index}.xml"),
        )
        part_types[slide_path] = PML_MIME + "slide+xml"
        part_types[notes_path] = PML_MIME + "notesSlide+xml"
    parts["ppt/presentation.xml"] = (
        f"<p:presentation {PML_NS}>"
        '<p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst>'
        '<p:notesMasterIdLst><p:notesMasterId r:id="rId2"/></p:notesMasterIdLst>'
        f"<p:sldIdLst>{''.join(slide_ids)}</p:sldIdLst>"
        '<p:sldSz cx="12192000" cy="6858000"/><p:notesSz cx="6858000" cy="9144000"/>'
        "</p:presentation>"
    )
    parts["ppt/_rels/presentation.xml.rels"] = _relationships(*relationships)
    return _zip(parts, part_types)
