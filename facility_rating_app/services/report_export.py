"""Atomic Excel/CSV report output, retaining exact decimals and literal text."""
import csv
import logging
from pathlib import Path
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from facility_rating_app.services.report_service import Report
from facility_rating_app.services.export_utils import atomic_output, excel_value


def csv_value(value: object) -> str:
    if value is None:
        return ''
    text = str(value)
    # CSV lacks cell types. Protect textual spreadsheet expressions; numeric negatives remain numeric.
    if isinstance(value, str) and (text.lstrip().startswith(('=', '+', '-', '@')) or text.startswith(('\t', '\r', '\n'))):
        return "'" + text
    return text


def export_report(report: Report, path: str) -> None:
    target = Path(path)
    if target.suffix.lower() not in {'.csv', '.xlsx'}:
        raise ValueError('Choose an .xlsx or .csv filename.')
    with atomic_output(target) as temporary:
        if target.suffix.lower() == '.csv':
            with open(temporary, 'w', encoding='utf-8-sig', newline='') as stream:
                writer = csv.writer(stream)
                writer.writerow([key for key, _ in report.metadata] + list(report.headers))
                prefix = [value for _, value in report.metadata]
                for row in report.rows:
                    writer.writerow([csv_value(value) for value in (*prefix, *row)])
        else:
            book = Workbook()
            try:
                summary = book.active
                summary.title = 'Summary'
                sheet = book.create_sheet('Results')
                for output, rows in ((summary, (('Field', 'Value'), *report.metadata)), (sheet, (report.headers, *report.rows))):
                    for row_number, row in enumerate(rows, 1):
                        for column, value in enumerate(row, 1):
                            value = excel_value(value)
                            if isinstance(value, str) and len(value) > 32767:
                                raise ValueError('A report text field exceeds the Excel cell limit. Use CSV for this report.')
                            cell = output.cell(row_number, column, value)
                            if isinstance(value, str):
                                cell.data_type = 's'
                            if isinstance(value, (float, int)):
                                cell.number_format = '0.######'
                    for cell in output[1]:
                        cell.font = Font(bold=True, color='FFFFFF')
                        cell.fill = PatternFill('solid', fgColor='17365D')
                        output.column_dimensions[cell.column_letter].width = 24
                    output.freeze_panes = 'A2'
                    output.auto_filter.ref = output.dimensions
                summary.column_dimensions['B'].width = 100
                if report.column_groups:
                    sheet.title = 'Equipment Rating Matrix'
                    sheet.insert_rows(1, 5)
                    sheet['A1'] = 'Equipment rating report (MVA)'
                    sheet['A3'] = 'Exported from saved calculation ' + str(dict(report.metadata).get('Calculation ID', ''))
                    sheet['A5'] = str(dict(report.metadata).get('Facility', ''))
                    sheet['A5'].data_type = 's'
                    first_rating = next(i + 1 for i, group in enumerate(report.column_groups) if group)
                    sheet.merge_cells(start_row=5, start_column=1, end_row=5, end_column=first_rating - 1)
                    for column, group in enumerate(report.column_groups, 1):
                        if report.headers[column - 1] == 'Source Metadata':
                            sheet.column_dimensions[sheet.cell(6, column).column_letter].hidden = True
                        if group:
                            sheet.cell(5, column, group)
                            sheet.cell(6, column, report.headers[column - 1][len(group) + 1:])
                            sheet.column_dimensions[sheet.cell(6, column).column_letter].width = 17
                        sheet.cell(5, column).font = Font(bold=True)
                        sheet.cell(6, column).alignment = Alignment(wrap_text=True, vertical='center')
                    sheet.row_dimensions[6].height = 48
                    sheet.freeze_panes = sheet.cell(7, first_rating).coordinate
                    sheet.auto_filter.ref = f'A6:{sheet.cell(6 + len(report.rows), len(report.headers)).coordinate}'
                    sheet.sheet_view.showGridLines = False
                    sheet.print_title_rows = '1:6'
                    sheet.page_setup.orientation = 'landscape'
                if report.title == 'Final facility rating format':
                    sheet.title = 'Final Facility Rating'
                    sheet.insert_rows(1, 2)
                    sheet.insert_cols(1, 1)
                    sheet['B1'] = 'Facility ratings (MVA)'
                    sheet['B2'] = str(dict(report.metadata).get('Facility', ''))
                    sheet['B2'].data_type = 's'
                    sheet['B2'].font = Font(bold=True, size=14)
                    sheet.merge_cells('B2:J2')
                    sheet.column_dimensions['A'].width = 3
                    sheet.column_dimensions['B'].width = 24
                    for column in range(3, 11):
                        cell = sheet.cell(3, column)
                        cell.alignment = Alignment(wrap_text=True, horizontal='center', vertical='center')
                        sheet.column_dimensions[cell.column_letter].width = 17
                    sheet.row_dimensions[3].height = 34
                    sheet.freeze_panes = 'C4'
                    for row in sheet.iter_rows(min_row=4, min_col=3, max_col=10):
                        for cell in row:
                            if isinstance(cell.value, (int, float)):
                                cell.number_format = '#,##0' if cell.value == int(cell.value) else '#,##0.000000'
                    sheet.auto_filter.ref = f'B3:J{3 + len(report.rows)}'
                    sheet.sheet_view.showGridLines = False
                    sheet.sheet_properties.pageSetUpPr.fitToPage = True
                    sheet.page_setup.orientation = 'landscape'
                    sheet.page_setup.paperSize = sheet.PAPERSIZE_A3
                    sheet.page_setup.fitToWidth = 1
                    sheet.page_setup.fitToHeight = 1
                    sheet.print_options.horizontalCentered = True
                    sheet.print_area = f'B1:J{3 + len(report.rows)}'
                book.save(temporary)
            finally:
                book.close()
    logging.getLogger(__name__).info('Exported %s to %s', report.title, target)
