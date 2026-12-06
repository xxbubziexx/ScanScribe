"""Tests for Scanner Intelligence agent tools (read-only, bounded, ASR-aware)."""
import asyncio
import json
from datetime import datetime, timedelta

import pytest

from app.database import SessionLocal, init_db
from app.models.event import EntityObservation, Event, EventTranscriptLink, Monitor, SpanStore
from app.models.log_entry import LogEntry
from app.services.agent_tools import (
    ToolContext,
    TOOL_REGISTRY,
    execute_tool,
    gemini_tool_declarations,
    openai_tool_declarations,
)

MARK = "zq9marker"
TG = "ZQ9_AGENT_TEST_TG"


def _ctx() -> ToolContext:
    now = datetime.now()
    return ToolContext(scope_start=now - timedelta(hours=1), scope_end=now + timedelta(minutes=1), scope_desc="Past 1 Hour")


def _run(name, args):
    result, elapsed_ms = asyncio.run(execute_tool(name, args, _ctx()))
    assert elapsed_ms >= 0
    return result


@pytest.fixture(scope="module")
def seeded():
    init_db()
    now = datetime.now()
    db = SessionLocal()
    ids = {}
    try:
        rows = [
            ("a", now - timedelta(seconds=90), "Engine 4 en route to the do all street rollover " + MARK),
            ("b", now - timedelta(seconds=60), "Medic 12 requesting a tent fifty " + MARK),
            ("c", now - timedelta(seconds=30), "Dispatch copies ten four " + MARK),
            ("deleted", now - timedelta(seconds=20), "Deleted traffic should never appear " + MARK),
        ]
        for key, ts, text in rows:
            entry = LogEntry(
                filename=f"agent_test_{key}.mp3",
                timestamp=ts,
                log_date=ts.strftime("%Y-%m-%d"),
                transcript=text,
                talkgroup=TG,
                is_deleted=(key == "deleted"),
            )
            db.add(entry)
            db.flush()
            ids[key] = entry.id

        monitor = Monitor(name="ZQ9 Agent Monitor", talkgroup_ids="[]")
        db.add(monitor)
        db.flush()
        event = Event(
            event_id="zq9-agent-event",
            monitor_id=monitor.id,
            status="open",
            event_type="Vehicle Rollover",
            location=f"Duval and Main {MARK}",
            units=json.dumps(["Engine 4"]),
            summary="Rollover with Engine 4 responding.",
        )
        db.add(event)
        db.flush()
        db.add(EventTranscriptLink(event_id=event.id, log_entry_id=ids["a"]))

        span = SpanStore(monitor_id=monitor.id, talkgroup=TG, transcript=f"Unit 112 en route to 1155 Walton Dr {MARK}", log_entry_id=ids["a"])
        db.add(span)
        db.flush()
        db.add(EntityObservation(span_store_id=span.id, monitor_id=monitor.id, talkgroup=TG, log_entry_id=ids["a"], ts=now - timedelta(seconds=90), label="UNIT", canonical="UNIT 112", raw="unit 112"))
        db.add(EntityObservation(span_store_id=span.id, monitor_id=monitor.id, talkgroup=TG, log_entry_id=ids["a"], ts=now - timedelta(seconds=90), label="ADDRESS", canonical="1155 WALTON DR", raw="1155 walton dr"))
        db.commit()

        ids["monitor"] = monitor.id
        ids["event"] = event.id
        ids["span"] = span.id
    finally:
        db.close()

    yield ids

    db = SessionLocal()
    try:
        db.query(EntityObservation).filter(EntityObservation.monitor_id == ids["monitor"]).delete()
        db.query(SpanStore).filter(SpanStore.monitor_id == ids["monitor"]).delete()
        db.query(EventTranscriptLink).filter(EventTranscriptLink.event_id == ids["event"]).delete()
        db.query(Event).filter(Event.id == ids["event"]).delete()
        db.query(Monitor).filter(Monitor.id == ids["monitor"]).delete()
        db.query(LogEntry).filter(LogEntry.talkgroup == TG).delete()
        db.commit()
    finally:
        db.close()


def test_search_matches_and_excludes_deleted(seeded):
    res = _run("search_transcripts", {"query": MARK})
    assert not res.is_error
    assert res.count == 3
    assert f"[TX-{seeded['a']} " in res.content
    assert f"[TX-{seeded['deleted']} " not in res.content
    assert seeded["a"] in res.cited_ids


def test_search_match_all_vs_any(seeded):
    any_res = _run("search_transcripts", {"query": f"{MARK} medic", "match": "any"})
    all_res = _run("search_transcripts", {"query": f"{MARK} medic", "match": "all"})
    assert any_res.count == 3
    assert all_res.count == 1
    assert f"[TX-{seeded['b']} " in all_res.content


def test_search_escapes_like_wildcards(seeded):
    res = _run("search_transcripts", {"query": "zq9%"})
    assert res.count == 0


def test_search_empty_result_warns_about_asr(seeded):
    res = _run("search_transcripts", {"query": "qqqnomatchqqq"})
    assert res.count == 0
    assert "does not prove" in res.content


def test_search_talkgroup_filter(seeded):
    hit = _run("search_transcripts", {"query": MARK, "talkgroup": "agent_test_tg"})
    miss = _run("search_transcripts", {"query": MARK, "talkgroup": "NO_SUCH_TG"})
    assert hit.count == 3
    assert miss.count == 0


def test_search_invalid_arguments_return_errors(seeded):
    assert _run("search_transcripts", {"query": MARK, "limit": 0}).is_error
    assert _run("search_transcripts", {}).is_error
    bad_time = _run("search_transcripts", {"query": MARK, "start_time": "last tuesday"})
    assert bad_time.is_error and "ISO 8601" in bad_time.content
    reversed_window = _run(
        "search_transcripts",
        {"query": MARK, "start_time": "2026-10-14T18:00", "end_time": "2026-10-14T17:00"},
    )
    assert reversed_window.is_error


def test_surrounding_marks_target_and_neighbors(seeded):
    res = _run("get_surrounding_transmissions", {"tx_id": seeded["b"], "window_seconds": 120})
    assert not res.is_error
    assert f">> [TX-{seeded['b']} " in res.content
    assert f"[TX-{seeded['a']} " in res.content
    assert f"[TX-{seeded['c']} " in res.content
    assert f"[TX-{seeded['deleted']} " not in res.content


def test_surrounding_missing_transmission(seeded):
    res = _run("get_surrounding_transmissions", {"tx_id": 2_000_000_000})
    assert res.is_error
    assert "not found" in res.content


def test_incident_records_query_and_links(seeded):
    res = _run("get_incident_records", {"query": MARK, "status": "open", "hours": 24})
    assert not res.is_error
    assert res.count == 1
    assert "Vehicle Rollover" in res.content
    assert f"[TX-{seeded['a']}]" in res.content
    closed = _run("get_incident_records", {"query": MARK, "status": "closed"})
    assert closed.count == 0


def test_talkgroup_activity(seeded):
    res = _run("get_talkgroup_activity", {"query": "agent_test", "hours": 1})
    assert not res.is_error
    assert res.count == 1
    assert f"{TG}: 3 transmission(s)" in res.content


def test_lookup_ner_entities_query_unit(seeded):
    res = _run("lookup_ner_entities", {"query": "112", "label": "UNIT"})
    assert not res.is_error
    assert res.count >= 1
    assert "UNIT: 'UNIT 112'" in res.content
    assert f"[TX-{seeded['a']}" in res.content
    assert seeded["a"] in res.cited_ids


def test_lookup_ner_entities_query_address(seeded):
    res = _run("lookup_ner_entities", {"query": "walton", "label": "ADDRESS"})
    assert not res.is_error
    assert res.count >= 1
    assert "ADDRESS: '1155 WALTON DR'" in res.content
    assert f"[TX-{seeded['a']}" in res.content


def test_lookup_ner_entities_aggregation(seeded):
    res = _run("lookup_ner_entities", {"label": "UNIT"})
    assert not res.is_error
    assert res.count >= 1
    assert "'UNIT 112'" in res.content


def test_lookup_ner_entities_empty(seeded):
    res = _run("lookup_ner_entities", {"query": "nonexistent_unit_9999"})
    assert not res.is_error
    assert res.count == 0
    assert "No NER entity observations found" in res.content


def test_unknown_tool_is_reported_not_raised():
    res = _run("drop_all_tables", {})
    assert res.is_error
    assert "Unknown tool" in res.content


def test_provider_declarations_are_schema_safe():
    openai_names = {t["function"]["name"] for t in openai_tool_declarations()}
    gemini_decls = gemini_tool_declarations()[0]["functionDeclarations"]
    assert "query_classified_transmissions" in openai_names
    assert "get_transmission_details" in openai_names
    assert openai_names == set(TOOL_REGISTRY) == {d["name"] for d in gemini_decls}
    for decl in gemini_decls:
        blob = json.dumps(decl["parameters"])
        # Gemini rejects these JSON-schema keywords
        for banned in ("anyOf", "additionalProperties", '"default"', '"title"'):
            assert banned not in blob


def test_scope_time_range_preset(seeded):
    ctx = ToolContext()
    assert not ctx.is_scoped
    res, _ = asyncio.run(execute_tool("scope_time_range", {"preset": "today"}, ctx))
    assert not res.is_error
    assert ctx.is_scoped
    assert ctx.scope_start is not None
    assert "TIME SCOPE ESTABLISHED" in res.content
    assert res.count >= 3


def test_scope_time_range_explicit_iso(seeded):
    ctx = ToolContext()
    now = datetime.now()
    start_iso = (now - timedelta(hours=2)).isoformat()
    end_iso = (now + timedelta(minutes=5)).isoformat()
    res, _ = asyncio.run(execute_tool("scope_time_range", {"start_time": start_iso, "end_time": end_iso}, ctx))
    assert not res.is_error
    assert ctx.is_scoped
    assert "TIME SCOPE ESTABLISHED" in res.content


def test_unscoped_query_is_refused(seeded):
    ctx = ToolContext()
    assert not ctx.is_scoped
    # search_transcripts without scope must refuse
    res, _ = asyncio.run(execute_tool("search_transcripts", {"query": "Engine"}, ctx))
    assert res.is_error
    assert "REFUSED: No active time scope" in res.content

    # lookup_ner_entities without scope must refuse
    res_ner, _ = asyncio.run(execute_tool("lookup_ner_entities", {"query": "112"}, ctx))
    assert res_ner.is_error
    assert "REFUSED: No active time scope" in res_ner.content

    # Scope the context first
    scope_res, _ = asyncio.run(execute_tool("scope_time_range", {"preset": "today"}, ctx))
    assert not scope_res.is_error

    # Now search succeeds
    res_after, _ = asyncio.run(execute_tool("search_transcripts", {"query": "Engine"}, ctx))
    assert not res_after.is_error
    assert res_after.count >= 1


def test_scope_incident_audio_valid(seeded):
    ctx = ToolContext()
    # seeded has tx IDs from 1 to 5
    res, _ = asyncio.run(
        execute_tool(
            "scope_incident_audio",
            {"incident_title": "Structure Fire Response", "tx_ids": [3, 1, 2]},
            ctx,
        )
    )
    assert not res.is_error
    assert "INCIDENT AUDIO SCOPE STAGED: 'Structure Fire Response'" in res.content
    assert res.count == 3
    # Ordered chronologically by timestamp (ID 1, 2, 3 in seed)
    assert res.cited_ids == [1, 2, 3]
    assert "[⚡ Scope Incident Audio (3 Transmissions)](scope:tx:1,2,3)" in res.content


def test_scope_incident_audio_nonexistent(seeded):
    ctx = ToolContext()
    res, _ = asyncio.run(
        execute_tool(
            "scope_incident_audio",
            {"incident_title": "Fake Incident", "tx_ids": [99999, 99998]},
            ctx,
        )
    )
    assert res.is_error
    assert "None of the provided transmission IDs" in res.content


@pytest.fixture(scope="module")
def modernbert_meta_seeded():
    init_db()
    now = datetime.now()
    tg_disp = "ZQ9_MB_DISP"
    tg_tac = "ZQ9_MB_TAC1"
    db = SessionLocal()
    ids = {}
    try:
        tx_init = LogEntry(
            filename="zq9_mb_init.mp3",
            timestamp=now - timedelta(seconds=120),
            log_date=now.strftime("%Y-%m-%d"),
            transcript="Engine 4 respond to 900 Pine St for structure fire",
            duration=6.5,
            confidence=0.93,
            talkgroup=tg_disp,
            radio_id="49004",
            radio_alias="Car 42",
            system_name="MOSWIN",
            tgid="3515",
            frequency="853.5000",
            extra_metadata=json.dumps({"tone": "NAC293", "dmr_slot": "Slot 1"}),
            is_deleted=False,
        )
        tx_unit = LogEntry(
            filename="zq9_mb_unit.mp3",
            timestamp=now - timedelta(seconds=60),
            log_date=now.strftime("%Y-%m-%d"),
            transcript="Engine 4 on scene heavy smoke",
            duration=4.0,
            confidence=0.90,
            talkgroup=tg_tac,
            radio_id="49004",
            radio_alias="Car 42",
            system_name="MOSWIN",
            tgid="3520",
            frequency="853.7500",
            is_deleted=False,
        )
        tx_noise = LogEntry(
            filename="zq9_mb_noise.mp3",
            timestamp=now - timedelta(seconds=30),
            log_date=now.strftime("%Y-%m-%d"),
            transcript="garbled static break squelch",
            duration=1.2,
            confidence=0.41,
            talkgroup=tg_disp,
            radio_id="99901",
            system_name="Analog VHF",
            is_deleted=False,
        )
        db.add_all([tx_init, tx_unit, tx_noise])
        db.flush()

        monitor = Monitor(name="ZQ9 ModernBERT Monitor", talkgroup_ids="[]")
        db.add(monitor)
        db.flush()

        event = Event(
            event_id="zq9-mb-event",
            monitor_id=monitor.id,
            status="open",
            event_type="Structure Fire",
            location="900 Pine St",
            units=json.dumps(["Engine 4"]),
            summary="Structure fire reported at 900 Pine St.",
        )
        db.add(event)
        db.flush()
        db.add(EventTranscriptLink(event_id=event.id, log_entry_id=tx_init.id))

        span_init = SpanStore(
            monitor_id=monitor.id,
            talkgroup=tg_disp,
            transcript=tx_init.transcript,
            evt_type="structure fire",
            units="Engine 4",
            addresses="900 Pine St",
            log_entry_id=tx_init.id,
            seq_label="INITIAL_DISPATCH",
            seq_score=0.96,
            suppressed_by_noise=False,
        )
        span_unit = SpanStore(
            monitor_id=monitor.id,
            talkgroup=tg_tac,
            transcript=tx_unit.transcript,
            units="Engine 4",
            log_entry_id=tx_unit.id,
            seq_label="UNIT_TO_DISPATCH",
            seq_score=0.89,
            suppressed_by_noise=False,
        )
        span_noise = SpanStore(
            monitor_id=monitor.id,
            talkgroup=tg_disp,
            transcript=tx_noise.transcript,
            units="GARBLED UNIT",
            log_entry_id=tx_noise.id,
            seq_label="NOISE_OR_GARBLED",
            seq_score=0.92,
            suppressed_by_noise=True,
        )
        db.add_all([span_init, span_unit, span_noise])
        db.flush()

        db.add_all([
            EntityObservation(
                span_store_id=span_init.id,
                monitor_id=monitor.id,
                talkgroup=tg_disp,
                log_entry_id=tx_init.id,
                ts=now - timedelta(seconds=120),
                label="UNIT",
                canonical="ENGINE 4",
                raw="Engine 4",
                confidence=0.94,
                start_char=0,
                end_char=8,
            ),
            EntityObservation(
                span_store_id=span_init.id,
                monitor_id=monitor.id,
                talkgroup=tg_disp,
                log_entry_id=tx_init.id,
                ts=now - timedelta(seconds=120),
                label="ADDRESS",
                canonical="900 PINE ST",
                raw="900 Pine St",
                confidence=0.88,
                start_char=20,
                end_char=31,
            ),
            EntityObservation(
                span_store_id=span_unit.id,
                monitor_id=monitor.id,
                talkgroup=tg_tac,
                log_entry_id=tx_unit.id,
                ts=now - timedelta(seconds=60),
                label="UNIT",
                canonical="ENGINE 4",
                raw="Engine 4",
                confidence=0.91,
                start_char=0,
                end_char=8,
            ),
            EntityObservation(
                span_store_id=span_noise.id,
                monitor_id=monitor.id,
                talkgroup=tg_disp,
                log_entry_id=tx_noise.id,
                ts=now - timedelta(seconds=30),
                label="UNIT",
                canonical="GARBLED UNIT",
                raw="garbled unit",
                confidence=0.45,
                start_char=0,
                end_char=7,
            ),
        ])
        db.commit()

        ids.update({
            "tx_init": tx_init.id,
            "tx_unit": tx_unit.id,
            "tx_noise": tx_noise.id,
            "monitor": monitor.id,
            "event": event.id,
            "tg_disp": tg_disp,
            "tg_tac": tg_tac,
        })
    finally:
        db.close()

    yield ids

    db = SessionLocal()
    try:
        db.query(EntityObservation).filter(EntityObservation.monitor_id == ids["monitor"]).delete()
        db.query(SpanStore).filter(SpanStore.monitor_id == ids["monitor"]).delete()
        db.query(EventTranscriptLink).filter(EventTranscriptLink.event_id == ids["event"]).delete()
        db.query(Event).filter(Event.id == ids["event"]).delete()
        db.query(Monitor).filter(Monitor.id == ids["monitor"]).delete()
        db.query(LogEntry).filter(LogEntry.talkgroup.in_([tg_disp, tg_tac])).delete(synchronize_session=False)
        db.commit()
    finally:
        db.close()


def test_query_classified_transmissions_filters_and_summary(modernbert_meta_seeded):
    s = modernbert_meta_seeded

    # Unscoped query must refuse
    unscoped_res, _ = asyncio.run(execute_tool("query_classified_transmissions", {"seq_label": "INITIAL_DISPATCH"}, ToolContext()))
    assert unscoped_res.is_error
    assert "REFUSED: No active time scope" in unscoped_res.content

    # Filter INITIAL_DISPATCH: includes radio telemetry, ModernBERT score, and NER tags
    res = _run("query_classified_transmissions", {"seq_label": "INITIAL_DISPATCH", "system_name": "MOSWIN"})
    assert not res.is_error
    assert res.count == 1
    assert f"[TX-{s['tx_init']} " in res.content
    assert "Sys: MOSWIN" in res.content
    assert "Freq: 853.5000" in res.content
    assert "RID: 49004 (Car 42)" in res.content
    assert "CLS: INITIAL_DISPATCH 96%" in res.content
    assert "NER: EVT_TYPE=structure fire; UNIT=Engine 4; ADDRESS=900 Pine St" in res.content

    # Default exclude_noise drops NOISE_OR_GARBLED
    clean_res = _run("query_classified_transmissions", {"talkgroup": "ZQ9_MB_"})
    assert not clean_res.is_error
    assert clean_res.count == 2
    assert f"[TX-{s['tx_noise']} " not in clean_res.content

    # Explicit NOISE_OR_GARBLED surfaces noise rows
    noise_res = _run("query_classified_transmissions", {"seq_label": "NOISE_OR_GARBLED", "talkgroup": "ZQ9_MB_"})
    assert not noise_res.is_error
    assert noise_res.count == 1
    assert f"[TX-{s['tx_noise']} " in noise_res.content
    assert "[NOISE-SUPPRESSED]" in noise_res.content

    # min_seq_score filters lower-scoring spans
    hi_res = _run("query_classified_transmissions", {"system_name": "MOSWIN", "min_seq_score": 0.93})
    assert hi_res.count == 1
    assert f"[TX-{s['tx_init']} " in hi_res.content

    # summary_only aggregates class counts cleanly
    sum_res = _run("query_classified_transmissions", {"system_name": "MOSWIN", "summary_only": True})
    assert not sum_res.is_error
    assert "INITIAL_DISPATCH: 1 tx" in sum_res.content
    assert "UNIT_TO_DISPATCH: 1 tx" in sum_res.content


def test_get_transmission_details_dossier(modernbert_meta_seeded):
    s = modernbert_meta_seeded
    res = _run("get_transmission_details", {"tx_id": s["tx_init"]})
    assert not res.is_error
    assert f"TRANSMISSION DETAILS: [TX-{s['tx_init']}]" in res.content
    assert "radio_id=49004" in res.content
    assert "tone=NAC293" in res.content
    assert "dmr_slot=Slot 1" in res.content
    assert "ModernBERT Classification: INITIAL_DISPATCH (score=96%, suppressed_by_noise=False)" in res.content
    assert "[UNIT] ENGINE 4 (raw='Engine 4', conf=94%, span=0..8)" in res.content
    assert "[EVENT zq9-mb-event | status=open | type=Structure Fire | location=900 Pine St]" in res.content
    assert res.cited_ids == [s["tx_init"]]

    miss = _run("get_transmission_details", {"tx_id": 2_000_000_999})
    assert miss.is_error
    assert "not found" in miss.content


def test_enriched_search_lookup_surrounding_talkgroup_radio_and_scope(modernbert_meta_seeded):
    s = modernbert_meta_seeded

    # search_transcripts with system_name, seq_label, exclude_noise
    sr = _run(
        "search_transcripts",
        {"query": "Engine", "system_name": "MOSWIN", "seq_label": "INITIAL_DISPATCH", "exclude_noise": True},
    )
    assert not sr.is_error
    assert sr.count == 1
    assert "CLS: INITIAL_DISPATCH 96%" in sr.content
    assert "RID: 49004 (Car 42)" in sr.content

    # lookup_ner_entities excludes noise by default, filters confidence + radio_id + seq_label
    ner_noise = _run("lookup_ner_entities", {"query": "GARBLED", "label": "UNIT"})
    assert ner_noise.count == 0

    ner_conf = _run(
        "lookup_ner_entities",
        {"query": "900", "radio_id": "49004", "min_confidence": 0.90},
    )
    assert ner_conf.count == 0  # 900 Pine St is 0.88

    ner_hit = _run(
        "lookup_ner_entities",
        {"query": "Engine", "label": "UNIT", "seq_label": "INITIAL_DISPATCH", "radio_id": "49004"},
    )
    assert ner_hit.count == 1
    assert "conf: 94%" in ner_hit.content
    assert "CLS: INITIAL_DISPATCH 96%" in ner_hit.content
    assert "RID: 49004 (Car 42)" in ner_hit.content

    ner_agg = _run("lookup_ner_entities", {"label": "UNIT", "system_name": "MOSWIN"})
    assert "'ENGINE 4': 2 mention(s)" in ner_agg.content
    assert "avg 92% conf" in ner_agg.content

    # get_radio_activity correlates spoken UNITs + cross-TG activity
    rad_tl = _run("get_radio_activity", {"radio_id": "49004"})
    assert rad_tl.count == 2
    assert "Correlated spoken UNITs (NER): ENGINE 4" in rad_tl.content
    assert s["tg_disp"] in rad_tl.content and s["tg_tac"] in rad_tl.content

    rad_sum = _run("get_radio_activity", {"system_name": "MOSWIN"})
    assert "RID 49004 (Car 42) [MOSWIN]: 2 tx, across 2 TG(s)" in rad_sum.content
    assert "spoken UNITs: ENGINE 4" in rad_sum.content

    # get_surrounding_transmissions with same_radio_only=True
    sur = _run("get_surrounding_transmissions", {"tx_id": s["tx_init"], "same_radio_only": True})
    assert f"[TX-{s['tx_unit']} " in sur.content
    assert f"[TX-{s['tx_noise']} " not in sur.content

    # get_talkgroup_activity reports system and unique RID count
    tg_act = _run("get_talkgroup_activity", {"system_name": "MOSWIN"})
    assert "Sys: MOSWIN" in tg_act.content
    assert "1 unique RID(s)" in tg_act.content

    # get_incident_records includes linked radios & systems
    inc = _run("get_incident_records", {"query": "Pine St"})
    assert "radios: 49004 (Car 42)" in inc.content
    assert "systems: MOSWIN" in inc.content

    # scope_time_range surfaces active systems, unique RIDs, ModernBERT classifications
    ctx = ToolContext()
    sc, _ = asyncio.run(execute_tool("scope_time_range", {"preset": "today"}, ctx))
    assert "Active systems:" in sc.content
    assert "Unique radio IDs:" in sc.content
    assert "ModernBERT classifications:" in sc.content


