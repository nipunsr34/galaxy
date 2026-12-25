"""
Render the first page of a PDF to PNG: ``python -I pdf_to_png.py <pdf> <longest edge in pixels>``

Run as a separate process because PDFs are user-supplied and the renderer is native code: a file
that crashes or hangs it must not take a Galaxy web process down. Writes the page count on the
first line of stdout, followed by the PNG. Must not import galaxy, to stay quick to start.
"""

import sys

import pypdfium2


def main(path: str, edge: int) -> None:
    pdf = pypdfium2.PdfDocument(path)
    page = pdf[0]
    # Scaling to a fixed size keeps absurd page dimensions from exhausting memory.
    image = page.render(scale=edge / max(*page.get_size(), 1)).to_pil()
    sys.stdout.buffer.write(b"%d\n" % len(pdf))
    image.save(sys.stdout.buffer, format="PNG")


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]))
