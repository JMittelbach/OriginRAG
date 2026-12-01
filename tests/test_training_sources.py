import csv

import fitz
import pytest

from originrag.training_sources import registered_pdf_pages
from originrag.training_store import TrainingStore


def pdf_fixture(tmp_path, content='A verified source passage about parasite biology.'):
    bib = tmp_path / 'bib'
    bib.mkdir()
    with fitz.open() as doc:
        page = doc.new_page()
        if content:
            page.insert_text((72, 72), content)
        doc.save(bib / 'paper.pdf')
    metadata = tmp_path / 'papers.tsv'
    with metadata.open('w') as handle:
        writer = csv.DictWriter(handle, fieldnames=['paper_id', 'local_pdf_relpath'], delimiter='\t')
        writer.writeheader()
        writer.writerow({'paper_id': 'PAPER', 'local_pdf_relpath': 'paper.pdf'})
    return bib, metadata


def test_real_pdf_fallback_copies_pages_privately_without_changing_library(tmp_path):
    bib, metadata = pdf_fixture(tmp_path)
    before = (bib / 'paper.pdf').read_bytes()
    store = TrainingStore(tmp_path / 'private')
    project = store.change({'action': 'create', 'name': 'Preflight', 'purpose': 'technical_preflight'}, reviewer='technical')
    store.change({'action': 'add_sources', 'project_id': project, 'revision': 0, 'paper_ids': ['PAPER']},
        reviewer='technical', catalogue=[{'paper_id': 'PAPER', 'title': 'Source'}], extraction_dir=tmp_path / 'not-created',
        pdf_loader=lambda p: registered_pdf_pages(p, metadata_files=[metadata], bib_roots=[bib]))
    assert 'verified source passage' in store.source(project, 'PAPER')['pages'][0]['text']
    assert not store.source(project, 'PAPER')['reviewed_by']
    assert (bib / 'paper.pdf').read_bytes() == before
    assert not (tmp_path / 'not-created').exists()
    assert not store.get(project)['runs']


def test_scanned_pdf_without_text_is_not_silently_accepted(tmp_path):
    bib, metadata = pdf_fixture(tmp_path, '')
    with pytest.raises(ValueError, match='OCR'):
        registered_pdf_pages('PAPER', metadata_files=[metadata], bib_roots=[bib])
    with pytest.raises(FileNotFoundError):
        registered_pdf_pages('UNKNOWN', metadata_files=[metadata], bib_roots=[bib])


def test_fallback_cannot_bypass_identity_or_path_checks(tmp_path):
    store = TrainingStore(tmp_path / 'private')
    project = store.change({'action': 'create', 'name': 'Preflight'}, reviewer='technical')
    def add(ids, loader):
        return store.change({'action': 'add_sources', 'project_id': project, 'revision': 0, 'paper_ids': ids},
            reviewer='technical', catalogue=[{'paper_id': 'PAPER'}], extraction_dir=tmp_path / 'missing', pdf_loader=loader)
    def forbidden(_):
        pytest.fail('Invalid IDs must be rejected before invoking the PDF loader.')
    with pytest.raises(ValueError, match='local library'):
        add(['../outside'], forbidden)
    with pytest.raises(ValueError, match='identity'):
        add(['PAPER'], lambda _: {'paper_id': 'WRONG', 'pages': [{'page': 1, 'text': 'text'}]})
    assert not store.get(project)['sources']


def test_unindexed_pdf_batch_is_bounded(tmp_path):
    store = TrainingStore(tmp_path / 'private')
    project = store.change({'action': 'create', 'name': 'Preflight'}, reviewer='technical')
    ids = [f'P{i}' for i in range(11)]
    with pytest.raises(ValueError, match='at most 10'):
        store.change({'action': 'add_sources', 'project_id': project, 'revision': 0, 'paper_ids': ids},
            reviewer='technical', catalogue=[{'paper_id': p} for p in ids], extraction_dir=tmp_path,
            pdf_loader=lambda _: pytest.fail('No extraction allowed for oversized batch.'))
    assert not store.get(project)['sources']
