from datetime import date
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.load_rebar import SHOP_WORK_TYPE
from app.models import (
    AuditLog, FactRebarItem, Photo, RebarPosition, ShiftMaterialItem, ShiftReport, ShiftRollcall,
    ShiftWorkItem, ShiftWorkRebarItem, ShopRecord, SignatureHistory, Site, User, WorkFact, Worker, WorkType,
)
from app.routers import reports
from app.security import current_user
from app.services.rebar import rebar_install_rows


def test_admin_delete_preserves_retained_facts_and_does_not_reuse_report_id():
    day = date(2026, 7, 3)
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)

    @event.listens_for(engine, 'connect')
    def enforce_foreign_keys(connection, _):
        connection.execute('PRAGMA foreign_keys=ON')

    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add_all([
            Site(id=1, name='Test site'), Worker(id=1, full_name='Test worker'),
            User(id=1, username='foreman', full_name='Test foreman', password_hash='unused', role='foreman'),
            User(id=2, username='admin', full_name='Test admin', password_hash='unused', role='admin'),
            WorkType(id=1, name='Монтаж арматуры', is_rebar=True),
            WorkType(id=2, name=SHOP_WORK_TYPE, is_shop=True),
            RebarPosition(id=1, planned_weight=100),
        ])
        db.flush()
        first = ShiftReport(site_id=1, foreman_id=1, report_date=day, status='verified')
        db.add(first)
        db.flush()
        rid = first.id
        db.add_all([
            SignatureHistory(entity='shift_report', entity_id=rid, data_hash='a' * 64),
            WorkFact(id=1, site_id=1, report_id=rid, work_type_id=1, foreman_id=1, fact_date=day, volume=20),
            WorkFact(id=2, site_id=1, report_id=rid, work_type_id=2, foreman_id=1, fact_date=day, volume=5,
                     is_auto=True, source='auto', client_uid=f'shop:1:{day}'),
            ShopRecord(id=1, position_id=1, record_date=day, weight=5, created_by_id=1),
        ])
        db.flush()
        db.add_all([
            ShiftWorkItem(id=1, report_id=rid, fact_id=1, work_type_id=1, volume=20),
            ShiftWorkItem(id=2, report_id=rid, fact_id=2, work_type_id=2, is_auto=True, volume=5),
            FactRebarItem(fact_id=1, position_id=1, count=1, weight=10),
            Photo(id=1, report_id=rid, fact_id=1, filename='archive.jpg', storage_key='test/archive.jpg'),
        ])
        db.flush()
        db.add_all([
            ShiftRollcall(report_id=rid, work_item_id=1, worker_id=1),
            ShiftMaterialItem(report_id=rid, work_item_id=1, manual_name='Test material', quantity=3),
            ShiftWorkRebarItem(work_item_id=1, position_id=1, count=2, weight=20),
        ])
        db.commit()
        before = rebar_install_rows(db)
        assert sum(weight for _, _, _, weight, _ in before) == 20

    app = FastAPI()
    app.include_router(reports.router, prefix='/api')
    admin = SimpleNamespace(id=2, username='admin', effective_role='admin')

    def local_db():
        with Session(engine, autoflush=False) as db:
            yield db

    app.dependency_overrides[get_db] = local_db
    app.dependency_overrides[current_user] = lambda: admin
    with TestClient(app) as api:
        assert api.delete(f'/api/reports/{rid}').json() == {'ok': True, 'deleted': rid}
        assert api.get(f'/api/reports/{rid}').status_code == 404
        assert api.delete(f'/api/reports/{rid}').status_code == 404

    with Session(engine) as db:
        assert db.get(WorkFact, 1).report_id is None and db.get(WorkFact, 1).volume == 20
        assert db.get(WorkFact, 2).report_id is None and db.get(WorkFact, 2).volume == 5
        assert db.get(ShopRecord, 1).weight == 5
        assert rebar_install_rows(db) == before
        assert db.get(Photo, 1).report_id is None and db.get(Photo, 1).fact_id == 1
        for model in (ShiftMaterialItem, ShiftRollcall, ShiftWorkItem, ShiftWorkRebarItem):
            assert not db.scalar(select(func.count()).select_from(model))
        log, = db.scalars(select(AuditLog).where(AuditLog.action == 'report_delete'))
        assert log.user_id == 2 and log.entity_id == str(rid)
        assert log.detail['status'] == 'verified'
        replacement = reports.get_or_create_report(db, db.get(User, 1), day, 'day')
        assert replacement.id > rid and replacement.status == 'draft'
        signature, = db.scalars(select(SignatureHistory))
        assert signature.entity_id == rid
        assert db.get(WorkFact, 2).report_id == replacement.id
    engine.dispose()
