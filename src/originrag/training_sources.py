from .library_pdf import open_registered_pdf


def registered_pdf_pages(paper_id, *, metadata_files, bib_roots):
    import fitz
    with open_registered_pdf(paper_id, metadata_files=metadata_files, bib_roots=bib_roots) as handle:
        payload = handle.read(50_000_001)
    if len(payload) > 50_000_000:
        raise ValueError('Training source exceeds the 50 MB PDF limit.')
    pages, characters = [], 0
    try:
        document = fitz.open(stream=payload, filetype='pdf')
    except (RuntimeError, ValueError) as exc:
        raise ValueError('This PDF could not be read. Check the original before importing it.') from exc
    with document:
        if document.needs_pass or len(document) > 300:
            raise ValueError('Use an unlocked paper with at most 300 PDF pages.')
        for number, page in enumerate(document, 1):
            value = page.get_text('text')
            characters += len(value.encode('utf-8'))
            if characters > 4_000_000:
                raise ValueError('Extracted paper text exceeds the pilot source limit.')
            if value.strip():
                pages.append({'page': number, 'text': value})
    if not pages:
        raise ValueError('No selectable PDF text found. OCR and identity review are needed before training.')
    return {'paper_id': paper_id, 'pages': pages}
