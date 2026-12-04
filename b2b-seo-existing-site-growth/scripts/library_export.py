"""Export the same filtered records to CSV or a basic Excel workbook."""

import csv
import io
import json
import re
import zipfile
from xml.sax.saxutils import escape

FIELDS = [
    ("keyword","原始关键词"),("group_title","中文需求组"),("group_english","英文主题"),("intent","搜索意图"),
    ("fit","业务相关性"),("target_page_name","目标页面"),("target_url","目标 URL"),("module_name","内容模块"),
    ("keyword_role","主词或辅助词"),("action","最终去向"),("reason","原因"),("semantic_evidence","证据"),
    ("archive_review_reason","竞品证据复核"),("archive_review_evidence","归档复核依据"),
    ("volume","搜索量"),("kd","KD"),("cpc","CPC"),("volume_ref","搜索量来源"),("kd_ref","KD 来源"),("cpc_ref","CPC 来源"),
    ("source_refs","来源行"),("source_files","原始文件"),("market","市场"),("language","语言"),
    ("state","分析状态"),("keyword_id","关键词 ID"),("group_id","需求组 ID"),("page_id","现网页号"),
    ("module_id","模块 ID"),("family_id","同义组 ID"),("ranking_refs","同词排名来源"),
]


def cell_value(value):
    if value is None:
        return ""
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False)
    return value


def export(rows, kind):
    values = [[label for _, label in FIELDS], *[[cell_value(r.get(key)) for key, _ in FIELDS] for r in rows]]
    if kind == "csv":
        out = io.StringIO(newline="")
        writer = csv.writer(out)
        writer.writerows([("'" + v if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@")) else v)
                          for v in line] for line in values)
        return out.getvalue().encode("utf-8-sig")
    return xlsx(values)


def xlsx(values):
    main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    pkg = "http://schemas.openxmlformats.org/package/2006/relationships"
    workbook = io.BytesIO()
    with zipfile.ZipFile(workbook, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0" encoding="UTF-8"?>'
                  '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                  '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                  '<Default Extension="xml" ContentType="application/xml"/>'
                  '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                  '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>')
        z.writestr("_rels/.rels", f'<Relationships xmlns="{pkg}"><Relationship Id="rId1" Type="{rel}/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        z.writestr("xl/_rels/workbook.xml.rels", f'<Relationships xmlns="{pkg}"><Relationship Id="rId1" Type="{rel}/worksheet" Target="worksheets/sheet1.xml"/></Relationships>')
        z.writestr("xl/workbook.xml", f'<workbook xmlns="{main}" xmlns:r="{rel}"><bookViews><workbookView/></bookViews><sheets><sheet name="整理后词库" sheetId="1" r:id="rId1"/></sheets></workbook>')
        columns = []
        for index in range(1, len(values[0]) + 1):
            name = ""
            while index:
                index, remainder = divmod(index - 1, 26)
                name = chr(65 + remainder) + name
            columns.append(name)
        xml = [f'<worksheet xmlns="{main}"><sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" state="frozen"/></sheetView></sheetViews><sheetData>']
        for n, row in enumerate(values, 1):
            xml.append(f'<row r="{n}">')
            for column, value in zip(columns, row, strict=True):
                coordinate = f'r="{column}{n}"'
                if isinstance(value, (float, int)):
                    xml.append(f'<c {coordinate}><v>{value}</v></c>')
                else:
                    content = escape(re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", value)[:32767])
                    xml.append(f'<c {coordinate} t="inlineStr"><is><t xml:space="preserve">{content}</t></is></c>')
            xml.append("</row>")
        xml.append("</sheetData></worksheet>")
        z.writestr("xl/worksheets/sheet1.xml", "".join(xml))
    return workbook.getvalue()
