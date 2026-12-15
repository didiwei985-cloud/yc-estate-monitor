import csv
import io

from fastapi.responses import Response
from openpyxl import Workbook
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen.canvas import Canvas

from .db import now


def safe(value):
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def table_response(name, rows, format, mode, updated=None, *, notes=None):
    headers = list(rows[0]) if rows else ["结果"]
    data = [[safe(row.get(key)) for key in headers] for row in rows]
    if format == "xlsx":
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "记录"
        sheet.append(headers)
        for row in data:
            sheet.append(row)
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        for column in sheet.columns:
            cells = list(column)
            sheet.column_dimensions[cells[0].column_letter].width = min(60, max(12, max(len(str(c.value or "")) for c in cells) + 4))
        meta = workbook.create_sheet("数据说明")
        descriptions = notes if notes is not None else (
            ("统计口径", "已覆盖记录；已签约及已备案合计"),
            ("状态说明", "站点原文与标准化状态均可核对，已售单列"),
        )
        for row in (("数据模式", "模拟数据" if mode == "demo" else "公开来源及标注的人工字段"),
                    ("导出时间", now()), ("最新有效数据", updated or "见记录"), *descriptions):
            meta.append(row)
        stream = io.BytesIO()
        workbook.save(stream)
        return Response(stream.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f'attachment; filename="{name}.xlsx"'})
    stream = io.StringIO()
    writer = csv.writer(stream)
    writer.writerow(headers)
    writer.writerows(data)
    return Response(stream.getvalue().encode("utf-8-sig"), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{name}.csv"'})


def pdf_response(name, title, lines):
    stream = io.BytesIO()
    font = "STSong-Light"
    pdfmetrics.registerFont(UnicodeCIDFont(font))
    canvas = Canvas(stream, pagesize=A4)
    canvas.setTitle(title)
    canvas.setFont(font, 21)
    canvas.drawString(45, 785, title)
    canvas.setFont(font, 11)
    y = 750
    for line in lines:
        for offset in range(0, max(1, len(line)), 44):
            if y < 55:
                canvas.showPage()
                canvas.setFont(font, 11)
                y = 785
            canvas.drawString(45, y, line[offset:offset+44])
            y -= 19
    canvas.save()
    return Response(stream.getvalue(), media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{name}.pdf"'})
