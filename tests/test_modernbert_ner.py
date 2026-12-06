"""Tests for Multi-Task ModernBERT NER + Sequence Classification integration."""
import json
from datetime import datetime
from unittest.mock import MagicMock, patch

import numpy as np
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event as sa_event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401 - register ORM models
from app.config import Config, EventsPipelineConfig
from app.database import Base
from app.main import app
from app.models.event import EntityObservation, Event, Monitor, SpanStore
from app.models.log_entry import LogEntry
from app.models.user import User
from app.routes.auth import get_current_user
from app.services import ner_service
from app.services.events.pipeline import process_transcript_for_monitor
from app.services.events.spans import (
    _build_ner_to_transcript_index_map,
    _map_ner_span_to_transcript,
    entity_observations_from_entities,
    span_store_from_entities,
)
from app.services.events_router_engine import build_user_prompt
from app.services.ner_multitask_model import (
    CANONICAL_NER_ENTITY_TYPES,
    CANONICAL_SEQ_LABELS,
    build_bio_label_list,
)


def _sqlite_session():
    eng = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @sa_event.listens_for(eng, "connect")
    def _fk(dbapi_conn, _conn_record):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON;")
        cur.close()

    Base.metadata.create_all(bind=eng)
    return eng, sessionmaker(autocommit=False, autoflush=False, bind=eng)


def test_canonical_labels_and_inspect_multitask_metadata(tmp_path):
    assert "DISPATCH_ACKNOWLEDGE" in CANONICAL_SEQ_LABELS
    assert len(CANONICAL_SEQ_LABELS) == 7

    bio = build_bio_label_list(CANONICAL_NER_ENTITY_TYPES)
    assert bio[0] == "O"
    assert len(bio) == 1 + 2 * len(CANONICAL_NER_ENTITY_TYPES)

    cfg = {
        "architectures": ["ModernBertForMultiTask"],
        "model_type": "modernbert",
        "multitask_type": "modernbert_ner_seq",
        "max_position_embeddings": 8192,
        "ner_id2label": {str(i): lbl for i, lbl in enumerate(bio)},
        "seq_id2label": {str(i): lbl for i, lbl in enumerate(sorted(CANONICAL_SEQ_LABELS))},
    }
    (tmp_path / "config.json").write_text(json.dumps(cfg), encoding="utf-8")

    meta = ner_service.inspect_model_target(str(tmp_path))
    assert meta["is_multitask"] is True
    assert meta["model_type"] == "modernbert"
    assert meta["max_position_embeddings"] == 8192
    assert set(meta["ner_labels"]) == set(CANONICAL_NER_ENTITY_TYPES)
    assert meta["seq_labels"] == sorted(CANONICAL_SEQ_LABELS)


def test_bpe_whole_word_grouping_and_punct_trim():
    text = "Engine 3104 en route to 147 Redbud Street,"
    # Byte-level BPE offsets where "Redbud" is split into " Red" (26..31) + "bud" (31..34)
    offsets = [
        (0, 0),    # [CLS]
        (0, 6),    # "Engine"
        (6, 11),   # " 3104"
        (11, 14),  # " en"
        (14, 20),  # " route"
        (20, 23),  # " to"
        (23, 27),  # " 147"
        (27, 31),  # " Red"
        (31, 34),  # "bud"
        (34, 41),  # " Street"
        (41, 42),  # ","
        (0, 0),    # [SEP]
    ]
    words = ner_service._group_subwords_into_words(text, offsets)
    assert [text[w["start"]:w["end"]] for w in words] == [
        "Engine",
        "3104",
        "en",
        "route",
        "to",
        "147",
        "Redbud",
        "Street",
        ",",
    ]
    assert words[6]["token_indices"] == [7, 8]

    ner_id2label = {
        0: "O",
        1: "B-ADDRESS",
        2: "I-ADDRESS",
        3: "B-UNIT",
        4: "I-UNIT",
        5: "B-STATUS",
        6: "I-STATUS",
    }
    ner_probs = np.zeros((len(offsets), len(ner_id2label)), dtype=np.float32)
    ner_probs[:, 0] = 0.95
    ner_probs[2] = np.array([0.01, 0.0, 0.0, 0.96, 0.0, 0.0, 0.0], dtype=np.float32)
    ner_probs[3] = np.array([0.01, 0.0, 0.0, 0.0, 0.0, 0.95, 0.0], dtype=np.float32)
    ner_probs[4] = np.array([0.01, 0.0, 0.0, 0.0, 0.0, 0.0, 0.94], dtype=np.float32)
    ner_probs[6] = np.array([0.01, 0.96, 0.0, 0.0, 0.0, 0.0, 0.0], dtype=np.float32)
    ner_probs[7] = np.array([0.01, 0.0, 0.95, 0.0, 0.0, 0.0, 0.0], dtype=np.float32)
    ner_probs[8] = np.array([0.90, 0.0, 0.10, 0.0, 0.0, 0.0, 0.0], dtype=np.float32)
    ner_probs[9] = np.array([0.01, 0.0, 0.95, 0.0, 0.0, 0.0, 0.0], dtype=np.float32)
    ner_probs[10] = np.array([0.01, 0.0, 0.92, 0.0, 0.0, 0.0, 0.0], dtype=np.float32)

    spans = ner_service._decode_bio_words(
        text=text,
        words=words,
        ner_probs=ner_probs,
        ner_id2label=ner_id2label,
        aggregation="first",
        min_score=0.5,
    )
    entities = ner_service._collect_entities(text, spans)
    assert entities == {
        "UNIT": ["3104"],
        "STATUS": ["en route"],
        "ADDRESS": ["147 Redbud Street"],
    }


def test_unified_predictor_multitask_and_noise_suppression(tmp_path):
    bio = build_bio_label_list(CANONICAL_NER_ENTITY_TYPES)
    ner_id2label = {str(i): lbl for i, lbl in enumerate(bio)}
    seq_labels = sorted(CANONICAL_SEQ_LABELS)
    seq_id2label = {str(i): lbl for i, lbl in enumerate(seq_labels)}

    cfg_payload = {
        "architectures": ["ModernBertForMultiTask"],
        "model_type": "modernbert",
        "multitask_type": "modernbert_ner_seq",
        "max_position_embeddings": 8192,
        "ner_id2label": ner_id2label,
        "seq_id2label": seq_id2label,
    }
    (tmp_path / "config.json").write_text(json.dumps(cfg_payload), encoding="utf-8")

    fake_cfg = MagicMock()
    fake_cfg.get_ner_id2label.return_value = {int(k): v for k, v in ner_id2label.items()}
    fake_cfg.get_seq_id2label.return_value = {int(k): v for k, v in seq_id2label.items()}

    fake_model = MagicMock()
    tok_mock = MagicMock()
    offset_list = [[0, 0], [0, 4], [5, 7], [8, 13], [0, 0]]
    offsets_obj = MagicMock()
    offsets_obj.tolist.return_value = offset_list
    tok_mock.return_value = {
        "input_ids": MagicMock(),
        "attention_mask": MagicMock(),
        "offset_mapping": [offsets_obj],
    }

    noise_idx = seq_labels.index("NOISE_OR_GARBLED")
    unit_idx = bio.index("B-UNIT")
    seq_probs = np.full((len(seq_labels),), 0.01, dtype=np.float32)
    seq_probs[noise_idx] = 0.95

    ner_probs = np.zeros((len(offset_list), len(bio)), dtype=np.float32)
    ner_probs[:, 0] = 0.95
    ner_probs[1, 0] = 0.02
    ner_probs[1, unit_idx] = 0.98

    with (
        patch("app.services.ner_service.is_modernbert_available", return_value=True),
        patch("app.services.ner_service.AutoTokenizer.from_pretrained", return_value=tok_mock),
        patch("app.services.ner_service.ModernBertMultiTaskConfig.from_pretrained", return_value=fake_cfg),
        patch("app.services.ner_service.ModernBertForMultiTask.from_pretrained", return_value=fake_model),
        patch("app.services.ner_service.torch.softmax") as mock_softmax,
    ):
        predictor = ner_service.UnifiedNerPredictor(str(tmp_path), device="cpu")
        assert predictor.is_multitask is True

        def _make_softmax(arr: np.ndarray):
            t = MagicMock()
            t.cpu.return_value.numpy.return_value = arr
            return t

        mock_softmax.side_effect = [_make_softmax(seq_probs), _make_softmax(seq_probs), _make_softmax(ner_probs)]
        suppressed = predictor.predict("3104 on scene", suppress_ner_on_noise=True, noise_threshold=0.5)
        assert suppressed["seq_label"] == "NOISE_OR_GARBLED"
        assert suppressed["suppressed_by_noise"] is True
        assert suppressed["entities"] == {}

        unsuppressed = predictor.predict("3104 on scene", suppress_ner_on_noise=False)
        assert unsuppressed["seq_label"] == "NOISE_OR_GARBLED"
        assert unsuppressed["suppressed_by_noise"] is False
        assert unsuppressed["entities"] == {"UNIT": ["3104"]}


def test_resolve_ner_target_honors_modernbert_path(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    mb_dir = tmp_path / "models" / "incident_modernbert_multitask"
    mb_dir.mkdir(parents=True)
    v1_dir = tmp_path / "models" / "incident_ner_v1"
    v1_dir.mkdir(parents=True)

    assert ner_service._resolve_ner_target("./models/incident_modernbert_multitask") == str(mb_dir.resolve())
    missing = ner_service._resolve_ner_target("./models/missing_modernbert")
    assert missing == str((tmp_path / "models" / "missing_modernbert").resolve())
    assert "incident_ner_v1" not in missing


def test_pipeline_noise_suppression_and_router_prompt_context():
    eng, Session = _sqlite_session()
    try:
        db = Session()
        mon = Monitor(
            name="Test Dept",
            enabled=True,
            talkgroup_ids='["FIRE-DISP"]',
            keyword_config='["EVT_TYPE"]',
        )
        db.add(mon)
        log = LogEntry(
            filename="static.mp3",
            timestamp=datetime(2026, 12, 5, 12, 0, 0),
            log_date="2026-12-05",
            transcript="Thank you for watching.",
            talkgroup="FIRE-DISP",
        )
        db.add(log)
        db.commit()
        monitor_id, log_entry_id = mon.id, log.id
        db.close()

        app_cfg = Config(
            events_pipeline=EventsPipelineConfig(
                enabled=True,
                ner_only=False,
                ner_model_path="./models/incident_modernbert_multitask",
                ner_suppress_on_noise=True,
                ner_noise_threshold=0.5,
            )
        )
        mock_settings = MagicMock()
        mock_settings.config = app_cfg

        noise_analysis = {
            "seq_label": "NOISE_OR_GARBLED",
            "seq_score": 0.97,
            "seq_scores": {"NOISE_OR_GARBLED": 0.97},
            "entities": {},
            "raw_output": [],
            "suppressed_by_noise": True,
            "latency_ms": 2.1,
        }

        with (
            patch("app.services.events.pipeline.EventsSessionLocal", Session),
            patch("app.services.events.pipeline.LogsSessionLocal", Session),
            patch("app.services.events.pipeline.get_settings", return_value=mock_settings),
            patch("app.services.events.pipeline.analyze_transcript", return_value=noise_analysis),
            patch("app.services.events.pipeline.EventsRouter") as mock_router,
            patch("app.services.events.pipeline.append_pipeline_debug") as mock_debug,
        ):
            process_transcript_for_monitor(
                monitor_id=monitor_id,
                talkgroup="FIRE-DISP",
                transcript="Thank you for watching.",
                log_entry_id=log_entry_id,
                log_timestamp=datetime(2026, 12, 5, 12, 0, 0),
            )

        assert mock_router.route_transcript.call_count == 0
        assert mock_debug.call_args.kwargs["action"] == "local_skip_noise"
        assert mock_debug.call_args.kwargs["seq_label"] == "NOISE_OR_GARBLED"

        verify_db = Session()
        assert verify_db.query(SpanStore).count() == 1
        verify_db.close()
    finally:
        eng.dispose()

    prompt = build_user_prompt(
        monitor_name="Fire Dept",
        talkgroup="FIRE-DISP",
        transcript="Engine 1 responding 123 Main St structure fire",
        entities={"UNIT": ["Engine 1"], "ADDRESS": ["123 Main St"], "EVT_TYPE": ["structure fire"]},
        seq_label="INITIAL_DISPATCH",
        seq_score=0.92,
    )
    assert "Transmission Classification (ModernBERT): INITIAL_DISPATCH (92%)" in prompt


def test_admin_router_exposes_modernbert_metadata_and_seq_labels():
    fake_user = User(id=1, username="admin", email="admin@localhost", is_active=True, is_admin=True)
    app.dependency_overrides[get_current_user] = lambda: fake_user
    orig_pipeline = ner_service._pipeline
    try:
        fake_predictor = MagicMock()
        fake_predictor.meta = {
            "model_type": "modernbert",
            "is_multitask": True,
            "seq_labels": list(CANONICAL_SEQ_LABELS),
        }
        ner_service._pipeline = fake_predictor

        app_cfg = Config(
            events_pipeline=EventsPipelineConfig(
                enabled=True,
                ner_only=False,
                ner_model_path="./models/incident_modernbert_multitask",
            )
        )
        mock_settings = MagicMock()
        mock_settings.config = app_cfg

        client = TestClient(app)
        with patch("app.routes.events.admin_router.get_settings", return_value=mock_settings):
            r_labels = client.get("/api/events/ner-labels")
            assert r_labels.status_code == 200
            labels_body = r_labels.json()
            assert "UNIT" in labels_body["labels"]
            assert labels_body["seq_labels"] == sorted(CANONICAL_SEQ_LABELS)

            r_status = client.get("/api/events/llm-status")
            assert r_status.status_code == 200
            status_body = r_status.json()
            assert status_body["status"] == "ok"
            assert status_body["model_type"] == "modernbert"
            assert status_body["is_multitask"] is True
            assert status_body["seq_labels"] == list(CANONICAL_SEQ_LABELS)
    finally:
        ner_service._pipeline = orig_pipeline
        app.dependency_overrides.clear()


def test_pipeline_skips_empty_dispatch_ack_chatter_with_open_event():
    eng, Session = _sqlite_session()
    try:
        db = Session()
        mon = Monitor(name="Fire", talkgroup_ids='["FIRE-DISP"]', keyword_config='["EVT_TYPE"]', enabled=True)
        db.add(mon)
        db.flush()
        le = LogEntry(
            filename="ack.wav",
            talkgroup="FIRE-DISP",
            transcript="Central copy.",
            timestamp=datetime(2026, 12, 5, 12, 5, 0),
        )
        db.add(le)
        db.flush()
        ev = Event(
            event_id="EVT-ACK-001",
            monitor_id=mon.id,
            event_type="FIRE",
            status="open",
        )
        db.add(ev)
        db.commit()
        mon_id, le_id = mon.id, le.id
        db.close()

        app_cfg = Config(
            events_pipeline=EventsPipelineConfig(
                enabled=True,
                ner_only=False,
                ner_model_path="./models/incident_modernbert_multitask",
                ner_suppress_on_noise=True,
                ner_noise_threshold=0.7,
            )
        )
        mock_settings = MagicMock()
        mock_settings.config = app_cfg

        ack_analysis = {
            "seq_label": "DISPATCH_ACKNOWLEDGE",
            "seq_score": 0.99,
            "seq_scores": {"DISPATCH_ACKNOWLEDGE": 0.99},
            "entities": {},
            "raw_output": [],
            "suppressed_by_noise": False,
            "latency_ms": 1.8,
        }

        with (
            patch("app.services.events.pipeline.EventsSessionLocal", Session),
            patch("app.services.events.pipeline.LogsSessionLocal", Session),
            patch("app.services.events.pipeline.get_settings", return_value=mock_settings),
            patch("app.services.events.pipeline.analyze_transcript", return_value=ack_analysis),
            patch("app.services.events.pipeline.EventsRouter") as mock_router,
            patch("app.services.events.pipeline.append_pipeline_debug") as mock_debug,
        ):
            process_transcript_for_monitor(
                monitor_id=mon_id,
                talkgroup="FIRE-DISP",
                transcript="Central copy.",
                log_entry_id=le_id,
                log_timestamp=datetime(2026, 12, 5, 12, 5, 0),
            )

        assert mock_router.route_transcript.call_count == 0
        assert mock_debug.call_args.kwargs["action"] == "local_skip_chatter"
        assert mock_debug.call_args.kwargs["seq_label"] == "DISPATCH_ACKNOWLEDGE"
    finally:
        eng.dispose()


def test_offset_mapping_and_pipeline_persists_classification_columns():
    transcript = "  3104, Redbud Street  "
    idx_map = _build_ner_to_transcript_index_map(transcript, strip_commas=True)
    # Cleaned string is "3104 Redbud Street": "3104" is 0..4 -> transcript[2:6], "Redbud Street" is 5..18 -> transcript[8:21]
    assert _map_ner_span_to_transcript(transcript, 0, 4, idx_map) == (2, 6)
    assert _map_ner_span_to_transcript(transcript, 5, 18, idx_map) == (8, 21)
    assert transcript[2:6] == "3104"
    assert transcript[8:21] == "Redbud Street"

    eng, Session = _sqlite_session()
    try:
        db = Session()
        mon = Monitor(name="Fire", talkgroup_ids='["FIRE-DISP"]', keyword_config='["EVT_TYPE"]', enabled=True)
        db.add(mon)
        db.flush()
        le = LogEntry(
            filename="disp.wav",
            talkgroup="FIRE-DISP",
            transcript="Engine 3104, 147 Redbud Street structure fire",
            timestamp=datetime(2026, 12, 5, 12, 10, 0),
        )
        db.add(le)
        db.commit()
        mon_id, le_id = mon.id, le.id
        db.close()

        app_cfg = Config(
            events_pipeline=EventsPipelineConfig(
                enabled=True,
                ner_only=True,
                ner_model_path="./models/incident_modernbert_multitask",
                ner_strip_commas=True,
            )
        )
        mock_settings = MagicMock()
        mock_settings.config = app_cfg

        # Cleaned text after strip_commas=True is "Engine 3104 147 Redbud Street structure fire"
        analysis = {
            "seq_label": "INITIAL_DISPATCH",
            "seq_score": 0.985,
            "seq_scores": {"INITIAL_DISPATCH": 0.985},
            "entities": {"UNIT": ["3104"], "ADDRESS": ["147 Redbud Street"], "EVT_TYPE": ["structure fire"]},
            "raw_output": [
                {"entity_group": "UNIT", "word": "3104", "start": 7, "end": 11, "score": 0.992},
                {"entity_group": "ADDRESS", "word": "147 Redbud Street", "start": 12, "end": 29, "score": 0.971},
                {"entity_group": "EVT_TYPE", "word": "structure fire", "start": 30, "end": 44, "score": 0.955},
            ],
            "suppressed_by_noise": False,
            "latency_ms": 14.0,
        }

        with (
            patch("app.services.events.pipeline.EventsSessionLocal", Session),
            patch("app.services.events.pipeline.LogsSessionLocal", Session),
            patch("app.services.events.pipeline.get_settings", return_value=mock_settings),
            patch("app.services.events.pipeline.analyze_transcript", return_value=analysis),
        ):
            process_transcript_for_monitor(
                monitor_id=mon_id,
                talkgroup="FIRE-DISP",
                transcript="Engine 3104, 147 Redbud Street structure fire",
                log_entry_id=le_id,
                log_timestamp=datetime(2026, 12, 5, 12, 10, 0),
            )

        verify_db = Session()
        span = verify_db.query(SpanStore).one()
        assert span.seq_label == "INITIAL_DISPATCH"
        assert round(span.seq_score, 3) == 0.985
        assert span.suppressed_by_noise is False

        obs_by_lbl = {o.label: o for o in verify_db.query(EntityObservation).all()}
        assert round(obs_by_lbl["UNIT"].confidence, 3) == 0.992
        assert span.transcript[obs_by_lbl["UNIT"].start_char:obs_by_lbl["UNIT"].end_char] == "3104"
        assert round(obs_by_lbl["ADDRESS"].confidence, 3) == 0.971
        assert span.transcript[obs_by_lbl["ADDRESS"].start_char:obs_by_lbl["ADDRESS"].end_char] == "147 Redbud Street"
        assert round(obs_by_lbl["EVT_TYPE"].confidence, 3) == 0.955
        assert span.transcript[obs_by_lbl["EVT_TYPE"].start_char:obs_by_lbl["EVT_TYPE"].end_char] == "structure fire"
        verify_db.close()
    finally:
        eng.dispose()
