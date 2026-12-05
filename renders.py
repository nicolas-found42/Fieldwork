"""Dependency-free renderers shared by the laptop app and offline browser worker."""

import json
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
UNORDERED = re.compile(r"^\s*[-*+]\s+")
ORDERED = re.compile(r"^\s*(\d{1,9})([.)])\s+")
WORD_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml."
WORD_INLINE = re.compile(r"\*\*([^*]+)\*\*|`([^`]+)`")
CUSTOM_PROPERTIES = "docProps/custom.xml"
CUSTOM_MIME = "application/vnd.openxmlformats-officedocument.custom-properties+xml"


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


def _markdown_paragraphs(markdown):
    parts = []
    separator = ""
    for line in markdown.splitlines():
        heading = HEADING.match(line)
        level, value = (len(heading[1]), heading[2]) if heading else (0, line)
        marker = UNORDERED.match(value) if not level else None
        if level or marker or ORDERED.match(value) or not value.strip():
            if parts:
                yield 0, False, "".join(parts)
                parts.clear()
            yield (
                level,
                bool(marker),
                value[marker.end() :] if marker else value.strip(),
            )
            separator = ""
            continue
        hard_break = value.endswith(("  ", "\\"))
        value = value.removesuffix("\\")
        parts.extend((separator, value.strip()))
        separator = "\n" if hard_break else " "
    if parts:
        yield 0, False, "".join(parts)


def _word_styles():
    headings = "".join(
        f'<w:style w:type="paragraph" w:styleId="Heading{level}">'
        f'<w:name w:val="heading {level}"/><w:basedOn w:val="Normal"/>'
        '<w:next w:val="Normal"/><w:qFormat/><w:pPr><w:keepNext/>'
        f'<w:spacing w:before="{240 if level > 1 else 0}" w:after="100"/>'
        f'<w:outlineLvl w:val="{level - 1}"/></w:pPr>'
        f'<w:rPr><w:b/><w:color w:val="182E2A"/><w:sz w:val="{size}"/></w:rPr></w:style>'
        for level, size in enumerate((38, 28, 24, 22, 22, 22), 1)
    )
    return (
        f'<w:styles xmlns:w="{WML}">'
        '<w:style w:type="paragraph" w:default="1" w:styleId="Normal">'
        '<w:name w:val="Normal"/><w:qFormat/><w:pPr><w:spacing w:after="100"/>'
        '</w:pPr><w:rPr><w:rFonts w:ascii="Arial" w:hAnsi="Arial"/><w:sz w:val="22"/><w:lang w:val="en"/>'
        f"</w:rPr></w:style>{headings}</w:styles>"
    )


def _word_run(value, formatting=""):
    return f'<w:r>{formatting}<w:t xml:space="preserve">{_text(value)}</w:t></w:r>'


def _word_runs(value):
    parts = []
    cursor = 0
    for match in WORD_INLINE.finditer(value):
        if match.start() > cursor:
            parts.append(_word_run(value[cursor : match.start()]))
        if match[1]:
            parts.append(_word_run(match[1], "<w:rPr><w:b/></w:rPr>"))
        else:
            parts.append(
                _word_run(
                    match[2],
                    '<w:rPr><w:rFonts w:ascii="Courier New" w:hAnsi="Courier New"/></w:rPr>',
                )
            )
        cursor = match.end()
    if cursor < len(value):
        parts.append(_word_run(value[cursor:]))
    return "".join(parts)


def _source_mapping(source_ids):
    return json.dumps(dict(enumerate(source_ids, 1)), ensure_ascii=False)


def _source_properties(source_ids):
    return (
        f'<Properties xmlns="{OFFICE_REL.replace("/relationships", "/custom-properties")}" '
        f'xmlns:vt="{OFFICE_REL.replace("/relationships", "/docPropsVTypes")}">'
        '<property fmtid="{D5CDD505-2E9C-101B-9397-08002B2CF9AE}" pid="2" name="Fieldwork source IDs">'
        f"<vt:lpwstr>{_text(_source_mapping(source_ids))}</vt:lpwstr></property></Properties>"
    )


def _word_numbering(instances):
    abstract = []
    for identifier, kind, label in [(0, "bullet", "•"), (1, "decimal", "%1."), (2, "decimal", "%1)")]:
        abstract.append(
            f'<w:abstractNum w:abstractNumId="{identifier}"><w:multiLevelType w:val="singleLevel"/>'
            f'<w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="{kind}"/>'
            f'<w:lvlText w:val="{label}"/><w:lvlJc w:val="left"/>'
            '<w:pPr><w:ind w:left="420" w:hanging="210"/></w:pPr></w:lvl></w:abstractNum>'
        )
    numbers = ['<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num>']
    for identifier, (delimiter, start) in enumerate(instances, 2):
        numbers.append(
            f'<w:num w:numId="{identifier}"><w:abstractNumId w:val="{1 if delimiter == "." else 2}"/>'
            f'<w:lvlOverride w:ilvl="0"><w:startOverride w:val="{start}"/></w:lvlOverride></w:num>'
        )
    return f'<w:numbering xmlns:w="{WML}">{"".join(abstract)}{"".join(numbers)}</w:numbering>'


def render_document(markdown, *, source_ids=()):
    paragraphs = []
    ordered_lists = []
    expected_item = None
    for level, bullet, value in _markdown_paragraphs(markdown):
        if not value:
            continue
        style = f'<w:pStyle w:val="Heading{level}"/>' if level else ""
        ordered = ORDERED.match(value) if not level and not bullet else None
        number_id = 1 if bullet else None
        if ordered:
            start, delimiter = int(ordered[1]), ordered[2]
            if (start, delimiter) != expected_item:
                ordered_lists.append((delimiter, start))
            number_id = len(ordered_lists) + 1
            expected_item = (start + 1, delimiter)
            value = value[ordered.end():]
        else:
            expected_item = None
        if number_id:
            style = f'<w:numPr><w:ilvl w:val="0"/><w:numId w:val="{number_id}"/></w:numPr>'
        runs = "<w:r><w:br/></w:r>".join(_word_runs(line) for line in value.split("\n"))
        paragraphs.append(f"<w:p><w:pPr>{style}</w:pPr>{runs}</w:p>")
    parts = {
        "_rels/.rels": _relationships(("officeDocument", "word/document.xml")),
        "word/_rels/document.xml.rels": _relationships(
            ("styles", "styles.xml"), ("numbering", "numbering.xml")
        ),
        "word/styles.xml": _word_styles(),
        "word/numbering.xml": _word_numbering(ordered_lists),
        "word/document.xml": (
            f'<w:document xmlns:w="{WML}"><w:body>'
            + "".join(paragraphs)
            + '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/>'
            '<w:pgMar w:top="1080" w:right="1080" w:bottom="1080" w:left="1080" '
            'w:header="360" w:footer="360" w:gutter="0"/></w:sectPr></w:body></w:document>'
        ),
    }
    types = {
        "word/document.xml": WORD_MIME + "document.main+xml",
        "word/styles.xml": WORD_MIME + "styles+xml",
        "word/numbering.xml": WORD_MIME + "numbering+xml",
    }
    if source_ids:
        parts["_rels/.rels"] = _relationships(
            ("officeDocument", "word/document.xml"),
            ("custom-properties", CUSTOM_PROPERTIES),
        )
        parts[CUSTOM_PROPERTIES] = _source_properties(source_ids)
        types[CUSTOM_PROPERTIES] = CUSTOM_MIME
    return _zip(parts, types)


def _pdf_stream(lines):
    commands = [b"BT", b"54 728 Td"]
    content_id = 0
    for _, level, value in lines:
        point_size = 16 if level == 1 else 12 if level else 10
        font_number = 2 if level else 1
        try:
            encoded = value.encode("cp1252")
        except UnicodeEncodeError as exc:
            raise ValueError(
                "This PDF font cannot represent part of the draft. Download the Word file to preserve all characters."
            ) from exc
        if value:
            commands.append(f"/Span <</MCID {content_id}>> BDC".encode())
            commands.append(f"/F{font_number} {point_size} Tf".encode())
            commands.append(b"<" + encoded.hex().encode() + b"> Tj")
            commands.append(b"EMC")
            content_id += 1
        commands.append(b"0 -15 Td")
    commands.append(b"ET")
    body = b"\n".join(commands) + b"\n"
    return f"<< /Length {len(body)} >>\nstream\n".encode() + body + b"endstream"


def _pdf_pages(lines):
    """Keep wrapped headings with the first nonblank line that follows them."""
    capacity = 44
    pages = [[]]
    start = 0
    while start < len(lines):
        end = start + 1
        if lines[start][1]:
            # Include successive heading fragments, subheadings and their spacing.
            while end < len(lines) and (lines[end][1] or not lines[end][2].strip()):
                end += 1
            end = min(end + 1, len(lines))
        length = end - start
        if length <= capacity < len(pages[-1]) + length:
            pages.append([])
        for line in lines[start:end]:
            if len(pages[-1]) == capacity:
                pages.append([])
            pages[-1].append(line)
        start = end
    return pages


def _pdf_structure(objects, blocks, page_refs, marked):
    # The structure tree owns logical reading order. The parent tree indexes
    # the same leaves by page and MCID so viewers can also resolve them in reverse.
    def reserve():
        objects.append(b"")
        return len(objects)

    def children(refs):
        return "[ " + " ".join(f"{ref} 0 R" for ref in refs) + " ]"

    def element(ref, tag, parent, kids, extra=""):
        objects[ref - 1] = f"<< /Type /StructElem /S /{tag} /P {parent} 0 R /K {kids} {extra}>>".encode()

    root, parent_tree, document = reserve(), reserve(), reserve()
    document_children, parent_rows = [], [[] for _ in page_refs]
    lists = []
    list_style = None
    for block, (level, style, value) in enumerate(blocks):
        if not value:
            continue
        parent, tag = document, f"H{level}" if level else "P"
        if style:
            if style != list_style:
                list_ref, list_style, items = reserve(), style, []
                lists.append((list_ref, list_style, items))
                document_children.append(list_ref)
            item = reserve()
            items.append(item)
            parent, tag = item, "LBody"
        else:
            list_style = None

        leaf = reserve()
        references = []
        for page, mcid in marked.get(block, ()):
            parent_rows[page].append(leaf)
            references.append(f"<< /Type /MCR /Pg {page_refs[page]} 0 R /MCID {mcid} >>")
        element(leaf, tag, parent, "[ " + " ".join(references) + " ]")
        if style:
            element(item, "LI", list_ref, children([leaf]))
        else:
            document_children.append(leaf)

    for ref, style, items in lists:
        element(ref, "L", document, children(items), f"/A << /O /List /ListNumbering /{style} >> ")
    element(document, "Document", root, children(document_children))
    nums = " ".join(f"{index} {children(row)}" for index, row in enumerate(parent_rows))
    objects[parent_tree - 1] = f"<< /Nums [ {nums} ] >>".encode()
    objects[root - 1] = (
        f"<< /Type /StructTreeRoot /K {document} 0 R /ParentTree {parent_tree} 0 R "
        f"/ParentTreeNextKey {len(page_refs)} >>"
    ).encode()
    return root


def _pdf_text(value):
    return "<" + (b"\xfe\xff" + value.encode("utf-16-be")).hex() + ">"


def render_pdf(markdown, *, source_ids=()):
    blocks = []
    for level, bullet, value in _markdown_paragraphs(markdown):
        style = "Disc" if bullet else "Decimal" if not level and ORDERED.match(value) else None
        value = INLINE_CODE.sub(r"\1", BOLD.sub(r"\1", value))
        blocks.append((level, style, f"• {value}" if bullet else value))
    lines = [
        (index, level, segment)
        for index, (level, _, line) in enumerate(blocks)
        for physical in line.split("\n")
        for segment in wrap(physical, 52 if level == 1 else 66 if level else 80) or [""]
    ]
    pages = _pdf_pages(lines)
    kids = " ".join(f"{5 + 2 * i} 0 R" for i in range(len(pages)))
    objects = [
        b"",
        f"<< /Type /Pages /Count {len(pages)} /Kids [ {kids} ] >>".encode(),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding /WinAnsiEncoding >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier-Bold /Encoding /WinAnsiEncoding >>",
    ]
    page_refs, marked = [], {}
    for index, page in enumerate(pages):
        page_refs.append(len(objects) + 1)
        stream_ref = len(objects) + 2
        objects.append(
            (
                "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                f"/StructParents {index} /Contents {stream_ref} 0 R "
                "/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> >>"
            ).encode()
        )
        objects.append(_pdf_stream(page))
        for mcid, (block, _, _) in enumerate(line for line in page if line[2]):
            marked.setdefault(block, []).append((index, mcid))
    structure = _pdf_structure(objects, blocks, page_refs, marked)
    objects[0] = (
        f"<< /Type /Catalog /Pages 2 0 R /StructTreeRoot {structure} 0 R "
        "/Lang (en) /MarkInfo << /Marked true >> /ViewerPreferences << /DisplayDocTitle true >> >>"
    ).encode()
    title = next((value for level, _, value in blocks if level == 1), "Fieldwork draft")
    subject = f" /Subject {_pdf_text(_source_mapping(source_ids))}" if source_ids else ""
    objects.append(f"<< /Title {_pdf_text(title)}{subject} >>".encode())
    info = f" /Info {len(objects)} 0 R"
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
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R{info} >>\nstartxref\n{xref}\n%%EOF\n".encode()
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


def _textbox(
    identifier, name, lines, box, *, size, color, bold=False, ph="", bullet=False
):
    left, top, width, height = box
    paragraph = (
        '<a:p><a:pPr marL="290000" indent="-230000"><a:buChar char="•"/></a:pPr>'
        if bullet
        else "<a:p>"
    )
    paragraphs = (
        "".join(
            f"{paragraph}<a:r>"
            f'<a:rPr lang="en-US" sz="{size}" b="{int(bold)}">'
            f'<a:solidFill><a:srgbClr val="{color}"/></a:solidFill></a:rPr>'
            f"<a:t>{_text(line)}</a:t></a:r></a:p>"
            for line in lines
        )
        or "<a:p/>"
    )
    placeholder = f'<p:ph type="{ph}" idx="{0 if ph == "title" else 1}"/>' if ph else ""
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


def render_deck(slides, evidence, *, source_ids=None):
    """Build a widescreen template with editable text and notes per slide."""
    if len(slides) > 60:
        raise ValueError(
            "This deck exceeds 60 slides. Split it into smaller decks before exporting."
        )
    if source_ids is None:
        source_ids = evidence
        evidence = [f"[{index}] Vault note" for index, _ in enumerate(evidence, 1)]
    if evidence:
        slides = [
            *slides,
            *(
                {
                    "title": "Source references"
                    if i == 0
                    else "Source references (continued)",
                    "bullets": evidence[i : i + 6],
                    "notes": "\n".join(
                        f"[{n}] {identity}"
                        for n, identity in enumerate(source_ids[i : i + 6], i + 1)
                    ),
                    "references": True,
                }
                for i in range(0, len(evidence), 6)
            ),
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
            ph="title",
        )
        bullet_shape = _textbox(
            3,
            "Slide outline",
            slide["bullets"],
            (680000, 1990000, 10700000, 4320000),
            size=1800 if slide.get("references") else 2300,
            color="314644",
            bullet=True,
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
