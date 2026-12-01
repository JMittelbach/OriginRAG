import pytest

import originrag.writing as writing


def test_large_curated_collection_roundtrip(tmp_path):
    catalogue = [dict(paper_id=f'P{i}', title=f'Paper {i}', author='Example', year='2026')
                 for i in range(510)]
    store = writing.WritingStore(tmp_path)
    collection = store.change({'action': 'create_collection', 'name': 'Curated papers'}, catalogue)
    for paper in catalogue:
        collection = store.change({**collection, 'action': 'collection_paper',
                                   'paper_id': paper['paper_id']}, catalogue)
    assert len(store.get(collection['id'], 'collections')['papers']) == 510
    assert len(store.collection_references(collection['id'], catalogue)['references']) == 510
    before = collection['revision']
    collection = store.change({**collection, 'action': 'collection_paper', 'paper_id': 'P509'}, catalogue)
    assert collection['revision'] == before
    assert len(collection['papers']) == 510


def test_collection_limit_allows_removal_and_rejects_new_members(tmp_path, monkeypatch):
    monkeypatch.setattr(writing, 'MAX_COLLECTION_PAPERS', 2)
    catalogue = [dict(paper_id=f'P{i}', title=f'Paper {i}') for i in range(3)]
    store = writing.WritingStore(tmp_path)
    collection = store.change({'action': 'create_collection', 'name': 'Small collection'}, catalogue)
    for paper in catalogue[:2]:
        collection = store.change({**collection, 'action': 'collection_paper',
                                   'paper_id': paper['paper_id']}, catalogue)
    with pytest.raises(ValueError, match='up to 2 papers'):
        store.change({**collection, 'action': 'collection_paper', 'paper_id': 'P2'}, catalogue)
    assert store.get(collection['id'], 'collections') == collection
    collection = store.change({**collection, 'action': 'collection_paper', 'paper_id': 'P0', 'remove': True}, catalogue)
    collection = store.change({**collection, 'action': 'collection_paper', 'paper_id': 'P2'}, catalogue)
    assert collection['papers'] == ['P1', 'P2']
