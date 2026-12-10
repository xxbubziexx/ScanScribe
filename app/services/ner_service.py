"""NER & Sequence Classification service supporting Multi-Task ModernBERT, single-task ModernBERT, and legacy BERT."""
import json
import logging
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

try:
    import torch

    _TORCH_AVAILABLE = True
except ImportError:
    torch = None  # type: ignore[assignment]
    _TORCH_AVAILABLE = False

try:
    from transformers import AutoModelForTokenClassification, AutoTokenizer

    _TRANSFORMERS_AVAILABLE = True
except ImportError:
    AutoModelForTokenClassification = None  # type: ignore[misc, assignment]
    AutoTokenizer = None  # type: ignore[misc, assignment]
    _TRANSFORMERS_AVAILABLE = False

try:
    from huggingface_hub import hf_hub_download
except ImportError:
    hf_hub_download = None  # type: ignore[assignment]

from ..config import get_settings
from .ner_multitask_model import (
    CANONICAL_NER_ENTITY_TYPES,
    CANONICAL_SEQ_LABELS,
    ModernBertForMultiTask,
    ModernBertMultiTaskConfig,
    is_modernbert_available,
)

logger = logging.getLogger(__name__)

_APP_ROOT = Path(__file__).resolve().parent.parent.parent
OUTER_PUNCT = ",.;:?!"

# Entity labels from the fine-tuned model (BIO tags normalized to type names).
ENTITY_LABELS = frozenset(CANONICAL_NER_ENTITY_TYPES)
SEQ_LABELS = frozenset(CANONICAL_SEQ_LABELS)

_pipeline: Any = None
_ner_lock = threading.Lock()


def is_loaded() -> bool:
    """True if NER model is loaded."""
    return _pipeline is not None


def get_model_metadata() -> Dict[str, Any]:
    """Return metadata describing the currently loaded NER/multi-task checkpoint."""
    if _pipeline is None:
        return {}
    meta = getattr(_pipeline, "meta", None)
    return dict(meta) if isinstance(meta, dict) else {}


def _normalize_label(label: str) -> str:
    """Strip B-/I- prefix to get normalized entity type."""
    if not label:
        return ""
    s = str(label).strip().upper()
    if s.startswith("B-") or s.startswith("I-"):
        return s[2:]
    return s


def _looks_like_hf_repo_id(model_path: str) -> bool:
    """True when model_path looks like a Hugging Face 'owner/repo' identifier rather than a filesystem path."""
    if "/" not in model_path:
        return False
    if model_path.startswith((".", "/", "~")) or "\\" in model_path:
        return False
    if len(model_path) >= 2 and model_path[1] == ":":
        return False
    return model_path.count("/") == 1


def _resolve_ner_target(model_path: str) -> str:
    """Resolve NER model load target from local directory or Hugging Face Hub."""
    raw = (model_path or "").strip() or "./models/incident_NER_public-safety_v1.0.0"
    direct = Path(raw)

    # 1. Exact configured directory path
    if direct.is_dir():
        return str(direct.resolve())

    # 2. Path relative to ScanScribe app root
    if not direct.is_absolute():
        app_rel = _APP_ROOT / raw
        if app_rel.is_dir():
            return str(app_rel.resolve())

    # 3. Same folder name under ./models or <app_root>/models (only for non-absolute paths)
    folder_name = direct.name
    if folder_name and not direct.is_absolute():
        ws_path = Path("models") / folder_name
        if ws_path.is_dir():
            return str(ws_path.resolve())
        app_root_ner = _APP_ROOT / "models" / folder_name
        if app_root_ner.is_dir():
            return str(app_root_ner.resolve())

    # 4. Explicit Hugging Face Hub repo ID (e.g. "xxbubziexx/incident_ner_v1")
    if _looks_like_hf_repo_id(raw) and not direct.exists():
        return raw

    # 5. Default HF Hub fallback only when a known shipped model folder name was configured
    if folder_name == "incident_NER_public-safety_v1.0.0":
        return "xxbubziexx/incident_NER_public-safety_v1.0.0"
    if folder_name == "incident_ner_v1":
        return "xxbubziexx/incident_ner_v1"

    return str(direct.resolve())


def inspect_model_target(target: str) -> Dict[str, Any]:
    """Read config.json from local directory or HF Hub to detect ModernBERT multi-task vs legacy checkpoints."""
    target_path = Path(target)
    cfg: Dict[str, Any] = {}
    cfg_file = target_path / "config.json"

    if cfg_file.is_file():
        try:
            cfg = json.loads(cfg_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("Failed parsing NER config.json at %s: %s", cfg_file, exc)
    elif "/" in target and hf_hub_download is not None:
        try:
            downloaded = hf_hub_download(repo_id=target, filename="config.json")
            cfg = json.loads(Path(downloaded).read_text(encoding="utf-8"))
        except Exception as exc:
            logger.debug("Could not inspect remote config.json for %s: %s", target, exc)

    architectures = list(cfg.get("architectures") or [])
    is_multitask = (
        cfg.get("multitask_type") == "modernbert_ner_seq"
        or "ModernBertForMultiTask" in architectures
    )
    ner_map = (cfg.get("ner_id2label") if is_multitask else cfg.get("id2label")) or {}
    seq_map = (cfg.get("seq_id2label") if is_multitask else {}) or {}

    ner_labels = sorted(
        {
            _normalize_label(str(lbl))
            for lbl in ner_map.values()
            if lbl and str(lbl).upper() != "O"
        }
    )
    seq_labels = [
        str(seq_map[k])
        for k in sorted(seq_map.keys(), key=lambda x: int(x))
        if seq_map.get(k)
    ]

    return {
        "path": str(target),
        "name": target_path.name if target_path.is_dir() else str(target),
        "is_multitask": bool(is_multitask),
        "model_type": str(cfg.get("model_type") or "unknown"),
        "architectures": architectures,
        "max_position_embeddings": int(cfg.get("max_position_embeddings", 512) or 512),
        "ner_labels": ner_labels,
        "seq_labels": seq_labels,
    }


def _trim_token_span(text: str, start: int, end: int) -> Tuple[int, int]:
    """Strip leading/trailing whitespace from a character span."""
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    return start, end


def _trim_outer_punctuation(text: str, start: int, end: int) -> Tuple[int, int]:
    """Trim whitespace and stray outer punctuation while preserving inner punctuation."""
    s, e = _trim_token_span(text, start, end)
    while s < e and text[s] in OUTER_PUNCT:
        s += 1
    while e > s and text[e - 1] in OUTER_PUNCT:
        e -= 1
    return _trim_token_span(text, s, e)


def _group_subwords_into_words(
    text: str,
    offsets: List[Tuple[int, int]],
) -> List[Dict[str, Any]]:
    """
    Group contiguous alphanumeric subword pieces into whole words via character offsets.

    Handles both ModernBERT byte-level BPE pieces (with 'Ġ' space prefixes) and legacy
    BERT WordPiece tokens identically without depending on tokenizer-specific markers.
    """
    words: List[Dict[str, Any]] = []
    for tok_idx, (raw_s, raw_e) in enumerate(offsets):
        if raw_s == raw_e:
            continue
        s, e = _trim_token_span(text, int(raw_s), int(raw_e))
        if s >= e:
            continue

        if words:
            prev = words[-1]
            prev_end = prev["end"]
            if prev_end == s and text[prev_end - 1].isalnum() and text[s].isalnum():
                prev["end"] = e
                prev["token_indices"].append(tok_idx)
                continue

        words.append({"start": s, "end": e, "token_indices": [tok_idx]})
    return words


def _aggregate_word_probs(
    ner_probs: np.ndarray,
    token_indices: List[int],
    aggregation: str,
) -> np.ndarray:
    sub = ner_probs[token_indices]
    if aggregation == "average":
        return sub.mean(axis=0)
    if aggregation == "max":
        return sub.max(axis=0)
    return sub[0]


def _decode_bio_words(
    text: str,
    words: List[Dict[str, Any]],
    ner_probs: Any,
    ner_id2label: Dict[int, str],
    aggregation: str,
    min_score: float,
) -> List[Dict[str, Any]]:
    """Aggregate subword probabilities per whole word and decode BIO spans."""
    probs_arr = np.asarray(ner_probs, dtype=np.float32)
    raw_spans: List[Dict[str, Any]] = []
    current: Optional[Dict[str, Any]] = None

    for w in words:
        word_probs = _aggregate_word_probs(probs_arr, w["token_indices"], aggregation)
        pred_id = int(np.argmax(word_probs))
        score = float(word_probs[pred_id])
        raw_tag = str(ner_id2label.get(pred_id, "O") or "O").strip()
        upper_tag = raw_tag.upper()

        if upper_tag == "O":
            if current is not None:
                raw_spans.append(current)
                current = None
            continue

        if upper_tag.startswith("B-"):
            if current is not None:
                raw_spans.append(current)
            current = {
                "label": upper_tag[2:],
                "start": w["start"],
                "end": w["end"],
                "scores": [score],
            }
        elif upper_tag.startswith("I-"):
            lbl = upper_tag[2:]
            if current is not None and current["label"] == lbl:
                current["end"] = w["end"]
                current["scores"].append(score)
            else:
                if current is not None:
                    raw_spans.append(current)
                current = {
                    "label": lbl,
                    "start": w["start"],
                    "end": w["end"],
                    "scores": [score],
                }
        else:
            if current is not None:
                raw_spans.append(current)
            current = {
                "label": upper_tag,
                "start": w["start"],
                "end": w["end"],
                "scores": [score],
            }

    if current is not None:
        raw_spans.append(current)

    spans: List[Dict[str, Any]] = []
    for sp in raw_spans:
        avg_score = sum(sp["scores"]) / len(sp["scores"])
        if avg_score < min_score:
            continue
        s, e = _trim_outer_punctuation(text, sp["start"], sp["end"])
        if s >= e:
            continue
        spans.append(
            {
                "entity_group": sp["label"],
                "word": text[s:e],
                "start": s,
                "end": e,
                "score": avg_score,
            }
        )
    return spans


def _collect_entities(text: str, spans: List[Dict[str, Any]]) -> Dict[str, List[str]]:
    """Filter spans to canonical ENTITY_LABELS and deduplicate case-insensitively per label."""
    out: Dict[str, List[str]] = {}
    seen: Dict[str, set] = {}
    for item in spans:
        entity = _normalize_label(item.get("entity_group") or item.get("entity", ""))
        if not entity or entity not in ENTITY_LABELS:
            continue
        start = int(item.get("start", 0))
        end = int(item.get("end", 0))
        word = (
            text[start:end].strip()
            if 0 <= start < end <= len(text)
            else str(item.get("word") or "").replace("##", "").strip()
        )
        if not word:
            continue
        bucket = seen.setdefault(entity, set())
        key = word.lower()
        if key not in bucket:
            bucket.add(key)
            out.setdefault(entity, []).append(word)
    return out


class UnifiedNerPredictor:
    """Thread-safe predictor supporting Multi-Task ModernBERT, single-task ModernBERT, and BERT."""

    def __init__(self, target: str, device: str = "cpu") -> None:
        if not _TORCH_AVAILABLE or torch is None:
            raise RuntimeError("PyTorch is required for NER inference")
        if not _TRANSFORMERS_AVAILABLE or AutoTokenizer is None:
            raise RuntimeError("transformers is required for NER inference")

        self.target = str(target)
        self.meta = inspect_model_target(self.target)
        self.is_multitask = bool(self.meta.get("is_multitask"))

        dev_lower = (device or "cpu").strip().lower()
        if dev_lower == "cuda" and torch.cuda.is_available():
            self.device = torch.device("cuda:0")
            is_bf16 = hasattr(torch.cuda, "is_bf16_supported") and torch.cuda.is_bf16_supported()
            self.dtype = torch.bfloat16 if is_bf16 else torch.float16
        elif dev_lower == "mps" and hasattr(torch.backends, "mps") and torch.backends.mps.is_available():
            self.device = torch.device("mps")
            self.dtype = torch.float32
        else:
            self.device = torch.device("cpu")
            self.dtype = torch.float32

        self.tokenizer = AutoTokenizer.from_pretrained(self.target)
        load_kwargs: Dict[str, Any] = {}
        if self.device.type == "cuda":
            load_kwargs["torch_dtype"] = self.dtype

        if self.is_multitask:
            if not is_modernbert_available():
                raise RuntimeError("ModernBERT checkpoint detected, but transformers>=4.48.0 is required")
            config = ModernBertMultiTaskConfig.from_pretrained(self.target)
            self.model = ModernBertForMultiTask.from_pretrained(
                self.target,
                config=config,
                **load_kwargs,
            )
            self.ner_id2label = config.get_ner_id2label()
            self.seq_id2label = config.get_seq_id2label()
        else:
            if self.meta.get("model_type") == "modernbert" and not is_modernbert_available():
                raise RuntimeError("ModernBERT checkpoint detected, but transformers>=4.48.0 is required")
            self.model = AutoModelForTokenClassification.from_pretrained(
                self.target,
                **load_kwargs,
            )
            raw_id2label = getattr(self.model.config, "id2label", {}) or {}
            self.ner_id2label = {int(k): str(v) for k, v in raw_id2label.items()}
            self.seq_id2label = {}

        self.model.to(self.device)
        self.model.eval()
        max_pos = int(self.meta.get("max_position_embeddings", 512) or 512)
        self.max_length = min(max_pos, 8192)

    def predict(
        self,
        text: str,
        threshold: float = 0.0,
        aggregation: str = "first",
        suppress_ner_on_noise: bool = False,
        noise_threshold: float = 0.5,
    ) -> Dict[str, Any]:
        """Run single-pass inference returning sequence classification and NER spans."""
        cleaned = (text or "").strip()
        if not cleaned:
            return {
                "seq_label": None,
                "seq_score": None,
                "seq_scores": {},
                "entities": {},
                "raw_output": [],
                "suppressed_by_noise": False,
                "latency_ms": 0.0,
            }

        t0 = time.perf_counter()
        enc = self.tokenizer(
            cleaned,
            return_offsets_mapping=True,
            return_tensors="pt",
            truncation=True,
            max_length=self.max_length,
        )
        raw_offsets = enc["offset_mapping"][0].tolist()
        offsets = [(int(s), int(e)) for s, e in raw_offsets]
        model_inputs = {
            "input_ids": enc["input_ids"].to(self.device),
            "attention_mask": enc["attention_mask"].to(self.device),
        }

        with torch.inference_mode():
            outputs = self.model(**model_inputs)

        seq_label: Optional[str] = None
        seq_score: Optional[float] = None
        seq_scores: Dict[str, float] = {}

        if self.is_multitask and getattr(outputs, "seq_logits", None) is not None:
            seq_probs = torch.softmax(outputs.seq_logits[0].float(), dim=-1).cpu().numpy()
            raw_scores = {
                self.seq_id2label[idx]: float(seq_probs[idx])
                for idx in range(len(self.seq_id2label))
                if idx in self.seq_id2label
            }
            seq_scores = dict(sorted(raw_scores.items(), key=lambda kv: kv[1], reverse=True))
            if seq_scores:
                seq_label, seq_score = next(iter(seq_scores.items()))

        if (
            suppress_ner_on_noise
            and seq_label == "NOISE_OR_GARBLED"
            and (seq_score or 0.0) >= float(noise_threshold)
        ):
            dt_ms = (time.perf_counter() - t0) * 1000.0
            return {
                "seq_label": seq_label,
                "seq_score": seq_score,
                "seq_scores": seq_scores,
                "entities": {},
                "raw_output": [],
                "suppressed_by_noise": True,
                "latency_ms": dt_ms,
            }

        ner_logits = outputs.ner_logits if self.is_multitask else outputs.logits
        ner_probs = torch.softmax(ner_logits[0].float(), dim=-1).cpu().numpy()
        words = _group_subwords_into_words(cleaned, offsets)
        raw_output = _decode_bio_words(
            text=cleaned,
            words=words,
            ner_probs=ner_probs,
            ner_id2label=self.ner_id2label,
            aggregation=aggregation,
            min_score=float(threshold or 0.0),
        )
        entities = _collect_entities(cleaned, raw_output)
        dt_ms = (time.perf_counter() - t0) * 1000.0

        return {
            "seq_label": seq_label,
            "seq_score": seq_score,
            "seq_scores": seq_scores,
            "entities": entities,
            "raw_output": raw_output,
            "suppressed_by_noise": False,
            "latency_ms": dt_ms,
        }


def _resolve_ner_device() -> str:
    """Resolve compute device honoring events_pipeline.ner_device then model.device (default 'cpu')."""
    if not _TORCH_AVAILABLE or torch is None:
        return "cpu"
    cfg = get_settings().config
    pipe_cfg = getattr(cfg, "events_pipeline", None)
    ner_dev = getattr(pipe_cfg, "ner_device", None)
    configured = str(ner_dev or getattr(cfg.model, "device", "cpu") or "cpu").strip().lower()
    if configured == "cuda":
        return "cuda" if torch.cuda.is_available() else "cpu"
    if configured == "mps":
        if hasattr(torch.backends, "mps") and torch.backends.mps.is_available():
            return "mps"
        return "cpu"
    return "cpu"


def load_ner_model(model_path: str) -> bool:
    """Load ModernBERT or legacy BERT NER model from local folder or Hugging Face Hub."""
    global _pipeline
    target = _resolve_ner_target(model_path)
    target_path = Path(target)
    if not target_path.is_dir() and not _looks_like_hf_repo_id(target):
        logger.error("NER model path is not a directory or valid HuggingFace repo: %s", target)
        return False
    if not _TRANSFORMERS_AVAILABLE:
        logger.error("Transformers library not available; cannot load NER model")
        return False

    try:
        device = _resolve_ner_device()
        predictor = UnifiedNerPredictor(target, device=device)
        _pipeline = predictor
        logger.info(
            "NER model loaded from %s (type=%s, multitask=%s, device=%s)",
            target,
            predictor.meta.get("model_type"),
            predictor.is_multitask,
            predictor.device,
        )
        return True
    except Exception as exc:
        logger.exception("Failed to load NER model from %s: %s", target, exc)
        _pipeline = None
        return False


def normalize_span_for_ner(text: str, strip_commas: bool) -> str:
    """
    Light pre-NER normalization. Only ASCII commas removed when strip_commas is True.
    Revert: set events_pipeline.ner_strip_commas: false in config.yml.
    """
    if not text:
        return ""
    if not strip_commas:
        return text
    return text.replace(",", "")


def _format_legacy_pipeline_results(text: str, raw_results: List[dict], threshold: float) -> Dict[str, Any]:
    """Normalize output when a callable mock pipeline is injected into `_pipeline` by unit tests."""
    results = list(raw_results or [])
    if threshold > 0.0:
        results = [r for r in results if float(r.get("score", 0)) >= threshold]
    entities = _collect_entities(text, results)
    return {
        "seq_label": None,
        "seq_score": None,
        "seq_scores": {},
        "entities": entities,
        "raw_output": results,
        "suppressed_by_noise": False,
        "latency_ms": 0.0,
    }


def analyze_transcript(
    transcript: str,
    threshold: float = 0.0,
    aggregation: str = "first",
    suppress_ner_on_noise: bool = False,
    noise_threshold: float = 0.5,
) -> Dict[str, Any]:
    """
    Run NER (and Sequence Classification when Multi-Task ModernBERT is loaded) on transcript.
    Returns dict with keys: seq_label, seq_score, seq_scores, entities, raw_output, suppressed_by_noise, latency_ms.
    """
    global _pipeline
    if not transcript or not transcript.strip():
        return {
            "seq_label": None,
            "seq_score": None,
            "seq_scores": {},
            "entities": {},
            "raw_output": [],
            "suppressed_by_noise": False,
            "latency_ms": 0.0,
        }
    if _pipeline is None:
        raise RuntimeError("NER model is not loaded")

    cleaned = transcript.strip()
    with _ner_lock:
        if isinstance(_pipeline, UnifiedNerPredictor) or not callable(_pipeline):
            return _pipeline.predict(
                cleaned,
                threshold=threshold,
                aggregation=aggregation,
                suppress_ner_on_noise=suppress_ner_on_noise,
                noise_threshold=noise_threshold,
            )
        raw_results = _pipeline(cleaned) or []
        return _format_legacy_pipeline_results(cleaned, raw_results, threshold)


def extract_entities(transcript: str, threshold: float = 0.0) -> Tuple[Dict[str, List[str]], List[dict]]:
    """Run NER on transcript and return (entities_dict, raw_pipeline_results)."""
    res = analyze_transcript(transcript, threshold=threshold)
    return res["entities"], res["raw_output"]


def parse_list_field(raw: Optional[str]) -> List[str]:
    """Parse a JSON array or comma-separated string into a list of trimmed strings."""
    if not raw or not str(raw).strip():
        return []
    s = str(raw).strip()
    if s.startswith("["):
        try:
            out = json.loads(s)
            return [str(x).strip() for x in out] if isinstance(out, list) else [s]
        except (json.JSONDecodeError, TypeError):
            pass
    return [x.strip() for x in s.split(",") if x.strip()]
