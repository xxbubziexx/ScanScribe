import asyncio
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
import numpy as np
import pytest
from app.config import ModelConfig
from app.services.transcription_engine import TranscriptionEngine


def test_vocab_alignment_english_model():
    engine = TranscriptionEngine()
    engine.model_name = "sepiaapps/whisper-small.en-police-radio"

    mock_model = MagicMock()
    mock_model.config.vocab_size = 51864
    mock_model.config.is_multilingual = False

    mock_proc_bad = MagicMock()
    mock_proc_bad.tokenizer = [0] * 51865  # Multilingual mismatch

    mock_proc_good = MagicMock()
    mock_proc_good.tokenizer = [0] * 51864  # Aligned English

    with patch("app.services.transcription_engine.WhisperForConditionalGeneration.from_pretrained", return_value=mock_model), \
         patch("app.services.transcription_engine.WhisperProcessor.from_pretrained", side_effect=[mock_proc_bad, mock_proc_good]):
        success = engine.load_model()
        assert success is True
        assert engine.is_english_only is True
        assert len(engine.processor.tokenizer) == 51864


def test_vocab_alignment_multilingual_model():
    engine = TranscriptionEngine()
    engine.model_name = "openai/whisper-small"

    mock_model = MagicMock()
    mock_model.config.vocab_size = 51865
    mock_model.config.is_multilingual = True

    mock_proc = MagicMock()
    mock_proc.tokenizer = [0] * 51865

    with patch("app.services.transcription_engine.WhisperForConditionalGeneration.from_pretrained", return_value=mock_model), \
         patch("app.services.transcription_engine.WhisperProcessor.from_pretrained", return_value=mock_proc):
        success = engine.load_model()
        assert success is True
        assert engine.is_english_only is False
        assert len(engine.processor.tokenizer) == 51865


def test_component_wise_processor_fallback():
    engine = TranscriptionEngine()
    engine.model_name = "sepiaapps/whisper-small.en-police-radio"

    mock_model = MagicMock()
    mock_model.config.vocab_size = 51864
    mock_model.config.is_multilingual = False

    mock_fe = MagicMock()
    mock_tok = MagicMock()
    mock_tok.__len__.return_value = 51864

    mock_proc = MagicMock()
    mock_proc.tokenizer = [0] * 51864

    mock_processor_cls = MagicMock(return_value=mock_proc)
    mock_processor_cls.from_pretrained.side_effect = TypeError("got multiple values for argument 'feature_extractor'")

    # WhisperProcessor.from_pretrained throws duplicate argument error
    with patch("app.services.transcription_engine.WhisperForConditionalGeneration.from_pretrained", return_value=mock_model), \
         patch("app.services.transcription_engine.WhisperProcessor", mock_processor_cls), \
         patch("transformers.AutoFeatureExtractor.from_pretrained", return_value=mock_fe), \
         patch("transformers.WhisperTokenizer.from_pretrained", return_value=mock_tok):
        success = engine.load_model()
        assert success is True
        assert engine.is_english_only is True
        assert len(engine.processor.tokenizer) == 51864


def test_default_model_config_and_target_resolution(tmp_path):
    from app.config import EventsPipelineConfig
    from app.services.ner_service import _resolve_ner_target

    assert ModelConfig().name == "scanscribe-public-safety-radio-v1.0.0"
    assert EventsPipelineConfig().ner_model_path == "./models/incident_NER_public-safety_v1.0.0"

    engine = TranscriptionEngine()
    engine.model_name = "scanscribe-public-safety-radio-v1.0.0"
    engine.model_path = tmp_path / "scanscribe-public-safety-radio-v1.0.0"
    engine.config.model.path = str(tmp_path)
    with patch("app.services.transcription_engine.Path.exists", return_value=False):
        assert engine._resolve_model_target() == "xxbubziexx/scanscribe-public-safety-radio-v1.0.0"

    engine.model_name = "whisper-small.en-police-radio"
    engine.model_path = tmp_path / "whisper-small.en-police-radio"
    with patch("app.services.transcription_engine.Path.exists", return_value=False):
        assert engine._resolve_model_target() == "sepiaapps/whisper-small.en-police-radio"

    engine.model_name = "whisper-small.en"
    engine.model_path = tmp_path / "whisper-small.en"
    with patch("app.services.transcription_engine.Path.exists", return_value=False):
        assert engine._resolve_model_target() == "openai/whisper-small.en"

    engine.model_name = "whisper-small"
    engine.model_path = tmp_path / "whisper-small"
    with patch("app.services.transcription_engine.Path.exists", return_value=False):
        assert engine._resolve_model_target() == "openai/whisper-small"

    with patch("app.services.ner_service.Path.is_dir", return_value=False), \
         patch("app.services.ner_service.Path.exists", return_value=False):
        assert _resolve_ner_target("./models/incident_NER_public-safety_v1.0.0") == "xxbubziexx/incident_NER_public-safety_v1.0.0"
        assert _resolve_ner_target("./models/incident_ner_v1") == "xxbubziexx/incident_ner_v1"


def test_build_gen_kwargs_multilingual_omits_forced_decoder_ids():
    engine = TranscriptionEngine()
    engine.is_english_only = False
    engine.model = MagicMock()
    engine.model.config.vocab_size = 51865
    engine.model.generation_config = SimpleNamespace(
        is_multilingual=True,
        lang_to_id={"<|en|>": 50259},
        task_to_id={"transcribe": 50359, "translate": 50358},
    )

    kwargs = engine._build_gen_kwargs(beam_size=5, forced_decoder_ids=[(1, 50259)])
    assert kwargs["num_beams"] == 5
    assert kwargs["output_scores"] is True
    assert kwargs["language"] == "en"
    assert kwargs["task"] == "transcribe"
    assert "forced_decoder_ids" not in kwargs


def test_build_gen_kwargs_english_only_omits_language_task_and_forced_ids():
    engine = TranscriptionEngine()
    engine.is_english_only = True
    engine.model = MagicMock()
    engine.model.config.vocab_size = 51864
    engine.model.generation_config = SimpleNamespace(is_multilingual=False)

    kwargs = engine._build_gen_kwargs(beam_size=3, forced_decoder_ids=[(1, 50259)])
    assert kwargs["num_beams"] == 3
    assert kwargs["output_scores"] is True
    assert "language" not in kwargs
    assert "task" not in kwargs
    assert "forced_decoder_ids" not in kwargs


def test_transcribe_sets_last_error_and_queue_processor_surfaces_it(tmp_path: Path):
    from app.services.queue_processor import QueueProcessor

    engine = TranscriptionEngine()
    engine.device = "cpu"
    engine.is_english_only = False
    engine.model = MagicMock()
    engine.model.dtype = "float32"
    engine.model.generate.side_effect = ValueError("synthetic generate failure")
    engine.processor = MagicMock()
    engine.processor.return_value.input_features.to.return_value = "features"

    audio_file = tmp_path / "12-13-26 4-25-52 PM_Test_Feed.mp3"
    audio_file.write_bytes(b"fake-audio")

    with patch("app.services.transcription_engine.librosa.load", return_value=(np.zeros(16000, dtype=np.float32), 16000)):
        out = engine.transcribe(audio_file)

    assert out is None
    assert engine.last_error == "ValueError: synthetic generate failure"

    qp = QueueProcessor()
    qp.engine = MagicMock()
    qp.engine.transcribe = MagicMock(return_value=None)
    qp.engine.last_error = "ValueError: synthetic generate failure"
    asyncio.run(qp._process_file(audio_file))
    assert "ValueError: synthetic generate failure" in (qp.last_failure_error or "")
    assert audio_file.name in (qp.last_failure_error or "")


def test_real_transformers_whisper_multilingual_and_english_only():
    """Run real transformers WhisperForConditionalGeneration in a clean subprocess (no conftest mocks)."""
    probe = subprocess.run(
        [sys.executable, "-c", "import torch, transformers, numpy"],
        capture_output=True,
        text=True,
        check=False,
    )
    if probe.returncode != 0:
        pytest.skip("Real torch/transformers not available in clean subprocess")

    script = """
import json
import numpy as np
import torch
from types import SimpleNamespace
from transformers import WhisperConfig, WhisperForConditionalGeneration
from app.services.transcription_engine import TranscriptionEngine

class FakeProc:
    def __call__(self, audio, sampling_rate=16000, return_tensors='pt'):
        return SimpleNamespace(input_features=torch.randn(1, 80, 3000))
    def batch_decode(self, sequences, skip_special_tokens=True):
        return ['unit 12 clear']

results = {}

# 1. Multilingual Whisper (51865)
cfg_multi = WhisperConfig(
    vocab_size=51865, d_model=64, encoder_layers=1, decoder_layers=1,
    encoder_attention_heads=2, decoder_attention_heads=2,
    encoder_ffn_dim=64, decoder_ffn_dim=64, num_mel_bins=80,
)
m_multi = WhisperForConditionalGeneration(cfg_multi).eval()
m_multi.generation_config.is_multilingual = True
m_multi.generation_config.lang_to_id = {'<|en|>': 50259}
m_multi.generation_config.task_to_id = {'transcribe': 50359, 'translate': 50358}
m_multi.generation_config.no_timestamps_token_id = 50363
m_multi.generation_config.decoder_start_token_id = 50258

eng_multi = TranscriptionEngine()
eng_multi.model = m_multi
eng_multi.processor = FakeProc()
eng_multi.device = 'cpu'
eng_multi.is_english_only = False
eng_multi.config.transcription.beam_size = 2
t1, c1 = eng_multi._transcribe_chunk(np.zeros(16000, dtype=np.float32))
results['multi'] = {'text': t1, 'conf': c1, 'kwargs': eng_multi._build_gen_kwargs(2)}

# 2. English-only Whisper (51864)
cfg_en = WhisperConfig(
    vocab_size=51864, d_model=64, encoder_layers=1, decoder_layers=1,
    encoder_attention_heads=2, decoder_attention_heads=2,
    encoder_ffn_dim=64, decoder_ffn_dim=64, num_mel_bins=80,
)
m_en = WhisperForConditionalGeneration(cfg_en).eval()
m_en.generation_config.is_multilingual = False

eng_en = TranscriptionEngine()
eng_en.model = m_en
eng_en.processor = FakeProc()
eng_en.device = 'cpu'
eng_en.is_english_only = True
eng_en.config.transcription.beam_size = 2
t2, c2 = eng_en._transcribe_chunk(np.zeros(16000, dtype=np.float32))
results['en'] = {'text': t2, 'conf': c2, 'kwargs': eng_en._build_gen_kwargs(2)}

print(json.dumps(results))
"""
    repo_root = Path(__file__).resolve().parent.parent
    res = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, f"Subprocess failed:\nSTDOUT:{res.stdout}\nSTDERR:{res.stderr}"
    payload = json.loads(res.stdout.strip().splitlines()[-1])

    assert payload["multi"]["text"] == "unit 12 clear"
    assert payload["multi"]["conf"] > 0.0
    assert payload["multi"]["kwargs"]["language"] == "en"
    assert payload["multi"]["kwargs"]["task"] == "transcribe"
    assert payload["multi"]["kwargs"]["output_scores"] is True
    assert "forced_decoder_ids" not in payload["multi"]["kwargs"]

    assert payload["en"]["text"] == "unit 12 clear"
    assert payload["en"]["conf"] > 0.0
    assert "language" not in payload["en"]["kwargs"]
    assert "task" not in payload["en"]["kwargs"]
    assert "forced_decoder_ids" not in payload["en"]["kwargs"]
