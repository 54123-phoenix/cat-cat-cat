from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from app.api.gallery import get_gallery
from app.database import Base
from app.models import Cat, CatImage, Sighting


@pytest.mark.parametrize('matching_cats,skip,limit', [(1, 0, 2), (4, 2, 4), (20, 5, 7)])
def test_gallery_keeps_two_queries_and_preserves_filtered_public_page(matching_cats, skip, limit):
    engine = create_engine('sqlite://')
    stamp = datetime(2026, 1, 1, tzinfo=timezone.utc)
    statements = []

    def record_query(_conn, _cursor, statement, _parameters, _context, _executemany):
        statements.append(statement)

    try:
        Base.metadata.create_all(engine)
        with Session(engine) as writer:
            for cat_id in range(1, matching_cats + 1):
                writer.add(Cat(id=cat_id, name=f'Cat {cat_id}', color='gold', location='East'))
                writer.add(CatImage(id=cat_id, cat_id=cat_id, image_path=f'/cat-{cat_id}.jpg', created_at=stamp))
                writer.add(Sighting(id=cat_id, cat_id=cat_id, image_path=f'/sighting-{cat_id}.jpg',
                                    status='approved', created_at=stamp))
            writer.add(Cat(id=99, name='Outside filter', color='gray', location='West'))
            writer.add(CatImage(id=99, cat_id=99, image_path='/outside.jpg', created_at=stamp))
            writer.add(Sighting(cat_id=99, image_path='/outside-sighting.jpg', status='approved', created_at=stamp))
            for status in ('pending', 'rejected'):
                writer.add(Sighting(cat_id=1, image_path=f'/{status}.jpg', status=status,
                                    created_at=stamp + timedelta(days=1)))
            writer.add(Sighting(cat_id=1, image_path=None, status='approved', created_at=stamp))
            writer.commit()

        # A fresh session prevents the seed data's identity map from hiding N+1 loads.
        event.listen(engine, 'before_cursor_execute', record_query)
        try:
            with Session(engine) as reader:
                result = get_gallery(skip=skip, limit=limit, color='GOLD', location='east', db=reader)
        finally:
            event.remove(engine, 'before_cursor_execute', record_query)

        expected = [(kind, cat_id, f'Cat {cat_id}')
                    for kind in ('sighting', 'cat')
                    for cat_id in range(matching_cats, 0, -1)]
        assert result['total'] == len(expected)
        assert result['has_more'] is (skip + limit < len(expected))
        assert [(row['type'], row['cat_id'], row['cat_name']) for row in result['items']] == expected[skip:skip + limit]
        assert len(statements) == 2, f'Gallery issued {len(statements)} queries for {matching_cats} cats'
    finally:
        engine.dispose()
