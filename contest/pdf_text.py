"""Extract text-layer evidence in a short-lived process, without opening links."""
import io
import json
import sys


def main():
    try:
        from pypdf import PdfReader
    except ImportError:
        return 2
    try:
        reader = PdfReader(io.BytesIO(sys.stdin.buffer.read(1024 * 1024 + 1)), strict=True)
        if reader.is_encrypted:
            return 3
        if len(reader.pages) > 100:
            return 4
        pages = []
        size = 0
        for page in reader.pages:
            text = page.extract_text() or ''
            size += len(text)
            if size > 50000:
                return 4
            pages.append(text)
        sys.stdout.buffer.write(json.dumps(pages, ensure_ascii=False).encode('utf8'))
        return 0
    except Exception:
        return 5


if __name__ == '__main__':
    sys.exit(main())
