"""Read worksheet values from a bounded OOXML download, without extracting it."""
import json
import posixpath
import sys
from xml.etree import ElementTree as ET
from zipfile import ZipFile

SHEET = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
REL = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'


def contains_answer(path, answer):
    with ZipFile(path) as book:
        entries = book.infolist()
        if len(entries) > 512 or sum(e.file_size for e in entries) > 12_000_000:
            raise ValueError('工作簿超过样本大小限制')

        def xml(name):
            data = book.read(name)
            if b'<!' in data.replace(b'\x00', b'').upper():
                raise ValueError('不支持此 XML 声明')
            return ET.fromstring(data)

        manifest = xml('[Content_Types].xml')
        if not any(e.get('ContentType', '').endswith('spreadsheetml.sheet.main+xml') for e in manifest):
            raise ValueError('缺少工作簿类型')
        sheets = xml('xl/workbook.xml').findall(f'{SHEET}sheets/{SHEET}sheet')
        targets = {r.get('Id'): r.get('Target') for r in xml('xl/_rels/workbook.xml.rels')
                   if r.get('Type', '').endswith('/worksheet') and not r.get('TargetMode')}
        strings = []
        if 'xl/sharedStrings.xml' in book.namelist():
            for si in xml('xl/sharedStrings.xml').findall(SHEET + 'si'):
                strings.append(''.join(t.text or '' for t in si.iter(SHEET + 't')))
        for sheet in sheets:
            target = targets.get(sheet.get(REL + 'id'))
            if not target:
                continue
            name = posixpath.normpath(posixpath.join('xl', target)).lstrip('/')
            for cell in xml(name).iter(SHEET + 'c'):
                value = cell.findtext(SHEET + 'v', '')
                if cell.get('t') == 's':
                    value = strings[int(value)]
                elif cell.get('t') == 'inlineStr':
                    value = ''.join(t.text or '' for t in cell.iter(SHEET + 't'))
                try:
                    if str(value).strip() == answer or float(value) == float(answer):
                        return True
                except ValueError:
                    continue
    return False


if __name__ == '__main__':
    try:
        ok = contains_answer(sys.argv[1], sys.argv[2])
        print(json.dumps({'ok': ok}))
    except Exception:
        print(json.dumps({'ok': False}))
