from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import models
from app.agents.cat_intel import answer_cat_intel
from app.agents.schemas import CatIntelRequest
from app.database import Base, get_db
from app.main import app


def _make_client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    def _override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    return engine, TestingSessionLocal, _override_get_db


def test_list_cats_and_sightings_and_heatmap_pagination_bounds():
    engine, _, override_db = _make_client()
    previous = app.dependency_overrides.get(get_db)
    app.dependency_overrides[get_db] = override_db
    try:
        client = TestClient(app)
        assert client.get("/api/cats?limit=-1").status_code == 422
        assert client.get("/api/cats?skip=-1").status_code == 422
        assert client.get("/api/cats?limit=999").status_code == 422
        assert client.get("/api/cats?skip=0&limit=10").status_code == 200

        assert client.get("/api/sightings?limit=-1").status_code == 422
        assert client.get("/api/sightings?skip=-1").status_code == 422
        assert client.get("/api/sightings?skip=0&limit=10").status_code == 200

        assert client.get("/api/map/heatmap?skip=-1").status_code == 400
        assert client.get("/api/map/heatmap?skip=0&limit=10").status_code == 200
    finally:
        if previous is None:
            app.dependency_overrides.pop(get_db, None)
        else:
            app.dependency_overrides[get_db] = previous
        engine.dispose()


def test_cat_intel_matches_library_location_hint_and_returns_observed_at():
    engine, SessionLocal, _ = _make_client()
    try:
        with SessionLocal() as db:
            cat = models.Cat(name="咸鱼", color="纯白", location="图书馆草坪")
            db.add(cat)
            db.flush()
            db.add(
                models.Sighting(
                    cat_id=cat.id,
                    status="approved",
                    location_name="图书馆草坪",
                    latitude=31.3013,
                    longitude=121.5043,
                )
            )
            db.commit()

            resp = answer_cat_intel(db, CatIntelRequest(message="图书馆最近有哪些猫？"))
            assert resp.intent == "location_activity"
            assert "图书馆" in resp.answer
            assert "咸鱼" in resp.answer
            assert resp.evidence and resp.evidence[0].observed_at is not None
    finally:
        engine.dispose()
