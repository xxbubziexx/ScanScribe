from unittest.mock import MagicMock, patch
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
