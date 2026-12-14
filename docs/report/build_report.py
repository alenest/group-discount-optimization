"""Сборка отчёта по НИР из размеченного текста и результатов экспериментов.

Отчёт собирается в DOCX, затем переводится в PDF. Номера страниц в содержании
определяются по готовому PDF и подставляются при повторной сборке, поэтому
содержание не нужно обновлять вручную.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import pymupdf
from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT, WD_TAB_LEADER
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn
from docx.shared import Cm, Pt
from docx.text.paragraph import Paragraph

import equations
from content import BLOCKS, STUDENT, GROUP, TOPIC, SUPERVISOR

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
TEMPLATE = HERE / "title_template.docx"
OUT_DOCX = HERE / "Отчет_НИР_Нестеров.docx"
OUT_PDF = HERE / "Отчет_НИР_Нестеров.pdf"
PAGES_FILE = HERE / "pages.json"
SOFFICE = Path("C:/Program Files/LibreOffice/program/soffice.exe")

BODY_LEFT = Cm(3.0)
BODY_RIGHT = Cm(1.5)
BODY_TOP = Cm(2.0)
BODY_BOTTOM = Cm(2.0)

BOLD_RE = re.compile(r"(\*\*.+?\*\*|\*[^*]+?\*)")
SUB_RE = re.compile(r"(?<![A-Za-z0-9])([A-Za-z])?_(?:\{([^{}]*)\}|([A-Za-z0-9]+))")


def _set_font(
    run,
    size: float = 14,
    *,
    bold: bool | None = None,
    italic: bool | None = None,
    font_name: str = "Times New Roman",
) -> None:
    run.font.name = font_name
    run.font.size = Pt(size)
    if bold is not None:
        run.font.bold = bold
    if italic is not None:
        run.font.italic = italic
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = rpr.makeelement(qn("w:rFonts"), {})
        rpr.append(rfonts)
    for attr in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
        rfonts.set(qn(attr), font_name)


def _add_styled(paragraph, text: str, size: float, *, bold: bool = False, italic: bool = False) -> None:
    """Добавить текст, оформляя индексы вида x_i и G_{k} как подстрочные."""
    position = 0
    for match in SUB_RE.finditer(text):
        chunk = text[position : match.start()]
        if chunk:
            _set_font(paragraph.add_run(chunk), size, bold=bold, italic=italic)
        base = match.group(1)
        if base:
            _set_font(paragraph.add_run(base), size, bold=bold, italic=italic)
        inner = match.group(2) if match.group(2) is not None else match.group(3)
        label = inner.replace("_", "")
        run = paragraph.add_run(label)
        word_index = label.isalpha() and len(label) > 1
        _set_font(run, size, bold=bold, italic=italic and not word_index)
        run.font.subscript = True
        position = match.end()
    tail = text[position:]
    if tail:
        _set_font(paragraph.add_run(tail), size, bold=bold, italic=italic)


def _add_inline(paragraph, text: str, size: float = 14) -> None:
    # Экранированная звёздочка не участвует в разметке курсива.
    text = text.replace("\\*", "\x00").replace(" %", "\u00a0%").replace(" = ", "\u00a0=\u00a0")
    position = 0
    for match in BOLD_RE.finditer(text):
        chunk = text[position : match.start()]
        if chunk:
            _add_styled(paragraph, chunk.replace("\x00", "*"), size)
        fragment = match.group(0)
        if fragment.startswith("**"):
            _add_styled(paragraph, fragment[2:-2].replace("\x00", "*"), size, bold=True)
        else:
            _add_styled(paragraph, fragment[1:-1].replace("\x00", "*"), size, italic=True)
        position = match.end()
    tail = text[position:]
    if tail:
        _add_styled(paragraph, tail.replace("\x00", "*"), size)


def _paragraph_format(paragraph, *, first_line: bool = True, size: float = 14) -> None:
    fmt = paragraph.paragraph_format
    fmt.space_before = Pt(0)
    fmt.space_after = Pt(0)
    fmt.line_spacing = 1.25
    fmt.first_line_indent = Cm(1.25) if first_line else Cm(0)
    paragraph.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY


def _add_page_field(paragraph) -> None:
    run = paragraph.add_run()
    _set_font(run, 14)
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    instruction = OxmlElement("w:instrText")
    instruction.set(qn("xml:space"), "preserve")
    instruction.text = "PAGE"
    separate = OxmlElement("w:fldChar")
    separate.set(qn("w:fldCharType"), "separate")
    text = OxmlElement("w:t")
    text.text = "2"
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    run._r.append(begin)
    run._r.append(instruction)
    run._r.append(separate)
    run._r.append(text)
    run._r.append(end)


def _drop_empty_before(document: Document, text: str, count: int) -> None:
    """Убрать пустые абзацы перед строкой с заданным текстом.

    Титульный лист шаблона набран с запасом пустых строк. После добавления темы
    и руководителя этот запас нужно частично убрать, иначе лист не помещается
    на одну страницу.
    """
    body = document.element.body
    children = list(body.iterchildren())
    target = None
    for index, child in enumerate(children):
        if child.tag == qn("w:p") and Paragraph(child, document).text.strip() == text:
            target = index
            break
    if target is None:
        return
    removed = 0
    index = target - 1
    while index >= 0 and removed < count:
        child = children[index]
        if child.tag != qn("w:p"):
            break
        if Paragraph(child, document).text.strip():
            break
        body.remove(child)
        removed += 1
        index -= 1


def _fill_title(document: Document) -> None:
    document.core_properties.author = STUDENT
    document.core_properties.last_modified_by = STUDENT
    document.core_properties.title = "Отчёт по научно-исследовательской работе"
    document.core_properties.subject = TOPIC
    document.core_properties.keywords = ""

    tables = document.tables
    # Фамилия и инициалы между двумя знаками подписи.
    name_cell = tables[2].rows[0].cells[1]
    name_cell.text = ""
    name_paragraph = name_cell.paragraphs[0]
    name_paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT
    _set_font(name_paragraph.add_run("            /      "), 11)
    _set_font(name_paragraph.add_run(STUDENT), 11)
    _set_font(name_paragraph.add_run("      /"), 11)

    group_cell = tables[3].rows[0].cells[1]
    group_cell.text = ""
    paragraph = group_cell.paragraphs[0]
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _set_font(paragraph.add_run(GROUP), 12)

    _drop_empty_before(document, "СТУДЕНТ", 2)
    _drop_empty_before(document, "ПРОМЕЖУТОЧНАЯ АТТЕСТАЦИЯ ПО ПРАКТИКЕ", 2)
    _drop_empty_before(document, "Москва", 2)

    # Тема отчёта ставится сразу после строки с наименованием практики.
    topic = document.add_paragraph()
    topic.alignment = WD_ALIGN_PARAGRAPH.CENTER
    topic.paragraph_format.space_before = Pt(10)
    topic.paragraph_format.space_after = Pt(0)
    topic.paragraph_format.line_spacing = 1.0
    _set_font(topic.add_run("на тему: «" + TOPIC + "»"), 14, italic=True)
    tables[1]._tbl.addnext(topic._p)

    # Руководитель занимает ближайшую пустую строку перед блоком аттестации,
    # чтобы не увеличивать высоту титульного листа.
    supervisor = document.add_paragraph()
    supervisor.alignment = WD_ALIGN_PARAGRAPH.LEFT
    supervisor.paragraph_format.space_before = Pt(0)
    supervisor.paragraph_format.space_after = Pt(0)
    supervisor.paragraph_format.line_spacing = 1.0
    _set_font(supervisor.add_run("Руководитель  "), 14)
    _set_font(supervisor.add_run("______________ / " + SUPERVISOR + " /"), 12)
    tables[3]._tbl.addnext(supervisor._p)


def _add_heading(document: Document, text: str, level: int) -> None:
    paragraph = document.add_paragraph()
    fmt = paragraph.paragraph_format
    fmt.space_before = Pt(6)
    fmt.space_after = Pt(6)
    fmt.line_spacing = 1.25
    if level == 1:
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        fmt.first_line_indent = Cm(0)
        fmt.page_break_before = True
        _set_font(paragraph.add_run(text), 14, bold=True)
    else:
        paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT
        fmt.first_line_indent = Cm(1.25)
        fmt.keep_with_next = True
        _set_font(paragraph.add_run(text), 14, bold=True)


def _add_paragraph(document: Document, text: str) -> None:
    paragraph = document.add_paragraph()
    _paragraph_format(paragraph)
    _add_inline(paragraph, text)


def _add_list(document: Document, items: list[str]) -> None:
    for item in items:
        paragraph = document.add_paragraph()
        _paragraph_format(paragraph)
        _add_inline(paragraph, "– " + item)


def _add_code(document: Document, text: str) -> None:
    paragraph = document.add_paragraph()
    fmt = paragraph.paragraph_format
    fmt.space_before = Pt(2)
    fmt.space_after = Pt(2)
    fmt.line_spacing = 1.0
    fmt.first_line_indent = Cm(0)
    fmt.left_indent = Cm(0)
    paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT
    lines = text.split("\n")
    run = paragraph.add_run(lines[0])
    for line in lines[1:]:
        run.add_break()
        run.add_text(line)
    _set_font(run, 9.5, font_name="Courier New")


def _fixed_layout(table) -> None:
    table.autofit = False
    tbl_pr = table._tbl.tblPr
    layout = OxmlElement("w:tblLayout")
    layout.set(qn("w:type"), "fixed")
    tbl_pr.append(layout)


def _add_table(document: Document, caption: str, rows: list[list[str]], widths: list[float] | None = None) -> None:
    label = document.add_paragraph()
    label.paragraph_format.space_before = Pt(6)
    label.paragraph_format.space_after = Pt(6)
    label.paragraph_format.line_spacing = 1.0
    label.alignment = WD_ALIGN_PARAGRAPH.LEFT
    label.paragraph_format.keep_with_next = True
    _set_font(label.add_run(caption), 12)

    table = document.add_table(rows=len(rows), cols=len(rows[0]))
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    _fixed_layout(table)
    size = 12 if len(rows[0]) <= 5 else (10.5 if len(rows[0]) <= 7 else 9)
    if widths:
        for column_index, width in enumerate(widths):
            table.columns[column_index].width = Cm(width)
            for cell in table.columns[column_index].cells:
                cell.width = Cm(width)
    # Небольшие таблицы не разрываются между страницами; очень длинная
    # таблица может переходить на следующую страницу с повтором заголовка.
    keep_together = len(rows) <= 30
    for row_index, values in enumerate(rows):
        for column_index, value in enumerate(values):
            cell = table.cell(row_index, column_index)
            cell.text = ""
            paragraph = cell.paragraphs[0]
            paragraph.alignment = (
                WD_ALIGN_PARAGRAPH.CENTER if row_index == 0 else WD_ALIGN_PARAGRAPH.LEFT
            )
            paragraph.paragraph_format.space_before = Pt(0)
            paragraph.paragraph_format.space_after = Pt(0)
            paragraph.paragraph_format.line_spacing = 1.0
            paragraph.paragraph_format.keep_with_next = keep_together and row_index < len(rows) - 1
            _add_inline(paragraph, value, size)
            if row_index == 0:
                for run in paragraph.runs:
                    run.font.bold = True
    header_props = table.rows[0]._tr.get_or_add_trPr()
    header_props.append(OxmlElement("w:tblHeader"))

    after = document.add_paragraph()
    after.paragraph_format.space_before = Pt(0)
    after.paragraph_format.space_after = Pt(0)
    after.paragraph_format.line_spacing = 1.0


def _add_equation(document: Document, name: str, number: str) -> None:
    """Формула по центру строки с номером у правого поля."""
    paragraph = document.add_paragraph()
    fmt = paragraph.paragraph_format
    fmt.space_before = Pt(6)
    fmt.space_after = Pt(6)
    fmt.line_spacing = 1.0
    fmt.first_line_indent = Cm(0)
    fmt.tab_stops.add_tab_stop(Cm(8.25), WD_TAB_ALIGNMENT.CENTER)
    fmt.tab_stops.add_tab_stop(Cm(16.5), WD_TAB_ALIGNMENT.RIGHT)
    paragraph.add_run("	")
    paragraph._p.append(parse_xml(equations.build(name)))
    _set_font(paragraph.add_run("	(" + number + ")"), 14)


def _add_figure(document: Document, path: str, caption: str) -> None:
    picture = document.add_picture(str(ROOT / path), width=Cm(15.5))
    picture.alignment = WD_ALIGN_PARAGRAPH.CENTER
    document.paragraphs[-1].paragraph_format.keep_with_next = True
    label = document.add_paragraph()
    label.alignment = WD_ALIGN_PARAGRAPH.CENTER
    label.paragraph_format.space_before = Pt(3)
    label.paragraph_format.space_after = Pt(6)
    label.paragraph_format.line_spacing = 1.0
    _set_font(label.add_run(caption), 12)


def _add_toc(document: Document, entries: list[tuple[int, str]], pages: dict[str, int]) -> None:
    title = document.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title.paragraph_format.space_after = Pt(12)
    _set_font(title.add_run("СОДЕРЖАНИЕ"), 14, bold=True)

    width = Cm(21.0) - BODY_LEFT - BODY_RIGHT
    for level, text in entries:
        paragraph = document.add_paragraph()
        fmt = paragraph.paragraph_format
        fmt.space_before = Pt(0)
        fmt.space_after = Pt(0)
        fmt.line_spacing = 1.25
        fmt.left_indent = Cm(0.0) if level == 1 else Cm(0.75)
        fmt.first_line_indent = Cm(0)
        paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT
        fmt.tab_stops.add_tab_stop(width, WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.DOTS)
        run = paragraph.add_run(text)
        _set_font(run, 14, bold=(level == 1))
        run = paragraph.add_run("\t" + str(pages.get(text, 0)))
        _set_font(run, 14)


def build(pages: dict[str, int]) -> Path:
    document = Document(TEMPLATE)
    _fill_title(document)

    section = document.add_section(WD_SECTION.NEW_PAGE)
    section.page_width = Cm(21.0)
    section.page_height = Cm(29.7)
    section.left_margin = BODY_LEFT
    section.right_margin = BODY_RIGHT
    section.top_margin = BODY_TOP
    section.bottom_margin = BODY_BOTTOM
    section.footer.is_linked_to_previous = False
    footer = section.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _add_page_field(footer)

    normal = document.styles["Normal"]
    normal.font.name = "Times New Roman"
    normal.font.size = Pt(14)
    normal.paragraph_format.space_before = Pt(0)
    normal.paragraph_format.space_after = Pt(0)
    normal.paragraph_format.line_spacing = 1.25

    # Переносы уменьшают разреженность выключенных строк в узких абзацах.
    settings = document.settings.element
    if settings.find(qn("w:autoHyphenation")) is None:
        settings.append(OxmlElement("w:autoHyphenation"))

    entries = [(level, text) for level, text in _entries()]
    _add_toc(document, entries, pages)

    for block in BLOCKS:
        kind = block[0]
        if kind == "h1":
            _add_heading(document, block[1], 1)
        elif kind == "h2":
            _add_heading(document, block[1], 2)
        elif kind == "p":
            _add_paragraph(document, block[1])
        elif kind == "list":
            _add_list(document, block[1])
        elif kind == "code":
            _add_code(document, block[1])
        elif kind == "table":
            widths = block[3] if len(block) > 3 else None
            _add_table(document, block[1], block[2], widths)
        elif kind == "fig":
            _add_figure(document, block[1], block[2])
        elif kind == "eq":
            _add_equation(document, block[1], block[2])
        else:
            raise ValueError(f"Неизвестный блок: {kind}")

    document.save(OUT_DOCX)
    return OUT_DOCX


def _entries() -> list[tuple[int, str]]:
    entries: list[tuple[int, str]] = []
    for block in BLOCKS:
        if block[0] == "h1":
            entries.append((1, block[1]))
        elif block[0] == "h2":
            entries.append((2, block[1]))
    return entries


def convert() -> Path:
    subprocess.run(
        [str(SOFFICE), "--headless", "--convert-to", "pdf", "--outdir", str(HERE), str(OUT_DOCX)],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return OUT_PDF


def _find_pages(entries: list[tuple[int, str]]) -> dict[str, int]:
    document = pymupdf.open(OUT_PDF)
    texts = [page.get_text() for page in document]
    pages: dict[str, int] = {}
    body_start = 0
    for index, page_text in enumerate(texts):
        # Строки содержания тоже содержат названия разделов, поэтому поиск
        # начинается со страницы, следующей за содержанием.
        if "СОДЕРЖАНИЕ" in page_text:
            body_start = index + 1
            break
    for _, text in entries:
        needle = text if len(text) <= 60 else text[:60]
        for index in range(body_start, len(texts)):
            if needle in texts[index]:
                pages[text] = index + 1
                break
    return pages


def main() -> None:
    pages: dict[str, int] = {}
    if PAGES_FILE.exists():
        pages = json.loads(PAGES_FILE.read_text(encoding="utf-8"))

    for _ in range(5):
        build(pages)
        convert()
        found = _find_pages(_entries())
        if found == pages:
            break
        pages = found
    PAGES_FILE.write_text(json.dumps(pages, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    build(pages)
    convert()
    print(OUT_DOCX)
    print(OUT_PDF)


if __name__ == "__main__":
    main()
