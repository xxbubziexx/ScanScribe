"""Whisper transcription engine with CPU/GPU optimization."""
import ctypes
import gc
import logging
import os
from pathlib import Path
import sys
import tempfile
import time
import traceback
from typing import Optional, Dict, Any
import librosa
import numpy as np
import soundfile as sf
import torch
from transformers import WhisperProcessor, WhisperForConditionalGeneration

from ..config import get_settings
from ..utils.audio_file_ops import safe_unlink

try:
    from silero_vad import load_silero_vad, get_speech_timestamps
    _SILERO_AVAILABLE = True
except ImportError:
    _SILERO_AVAILABLE = False

logger = logging.getLogger(__name__)

# Get CPU count for optimization
CPU_COUNT = os.cpu_count() or 4

# Transcript value when VAD detects no speech (audio kept, Whisper skipped)
VAD_REJECTED_TRANSCRIPT = "VAD_REJECTED"


class TranscriptionOutOfMemoryError(RuntimeError):
    """Raised when Whisper generation exhausts GPU memory."""


def is_cuda_oom_error(exc: BaseException) -> bool:
    """
    Detect a CUDA out-of-memory error regardless of how it surfaces.

    CUDA raises either `torch.cuda.OutOfMemoryError` or a plain `RuntimeError`
    whose message contains "out of memory". Kernel errors are also reported
    asynchronously, so matching the message text is required — the type alone
    is not reliable.
    """
    if exc.__class__.__name__ in ("OutOfMemoryError", "CudaOutOfMemoryError"):
        return True
    return "out of memory" in str(exc).lower()


class TranscriptionEngine:
    """Whisper transcription engine optimized for CPU/GPU."""
    
    def __init__(self):
        """Initialize the transcription engine."""
        settings = get_settings()
        self.config = settings.config
        self.model = None
        self.processor = None
        self.device = None
        self.last_error: Optional[str] = None
        self.model_name = self.config.model.name
        self.model_path = Path(self.config.model.path) / self.model_name
        self._vad_model = None  # Lazy-loaded Silero VAD

    def refresh_from_settings(self) -> None:
        """Reload model/device settings before deferred model initialization."""
        settings = get_settings()
        self.config = settings.config
        if self.model is None:
            self.model_name = self.config.model.name
            self.model_path = Path(self.config.model.path) / self.model_name

    def _resolve_model_target(self) -> str:
        """
        Resolve the model identifier or filesystem path for Whisper.
        Prefers existing local directories, then relative ./models, then HuggingFace Hub IDs.
        """
        # 1. Configured local path
        if self.model_path.exists():
            return str(self.model_path)

        # 2. Local workspace directory ./models/<model_name>
        rel_path = Path("models") / self.model_name
        if rel_path.exists():
            return str(rel_path)

        # 3. ScanScribe public safety radio v1.0.0 default -> local or HF repo
        if self.model_name in ("scanscribe-public-safety-radio-v1.0.0",):
            alt_local = Path(self.config.model.path) / "scanscribe-public-safety-radio-v1.0.0"
            if alt_local.exists():
                return str(alt_local)
            alt_rel = Path("models") / "scanscribe-public-safety-radio-v1.0.0"
            if alt_rel.exists():
                return str(alt_rel)
            return "xxbubziexx/scanscribe-public-safety-radio-v1.0.0"

        # 4. Default Whisper small.en -> local or openai/whisper-small.en
        if self.model_name == "whisper-small.en":
            alt_local = Path(self.config.model.path) / "whisper-small.en"
            if alt_local.exists():
                return str(alt_local)
            alt_rel = Path("models") / "whisper-small.en"
            if alt_rel.exists():
                return str(alt_rel)
            return "openai/whisper-small.en"

        # 4b. Legacy Whisper small -> local or openai/whisper-small
        if self.model_name == "whisper-small":
            alt_local = Path(self.config.model.path) / "whisper-small"
            if alt_local.exists():
                return str(alt_local)
            alt_rel = Path("models") / "whisper-small"
            if alt_rel.exists():
                return str(alt_rel)
            return "openai/whisper-small"

        # 5. Legacy public safety aliases -> local whisper-small.en-police-radio
        if self.model_name in ("whisper-small.en-police-radio", "xxbubziexx-whisper-small-public-safety", "whisper-public-safety-latest2"):
            alt_local = Path(self.config.model.path) / "whisper-small.en-police-radio"
            if alt_local.exists():
                return str(alt_local)
            alt_rel = Path("models") / "whisper-small.en-police-radio"
            if alt_rel.exists():
                return str(alt_rel)
            # Default to Hugging Face Hub repo ID
            return "sepiaapps/whisper-small.en-police-radio"

        # 6. Legacy public safety v2 Final alias -> local or HF repo
        if self.model_name in ("whisper-small-public-safety-v2-FINAL", "whisper-small-public-safety-v2"):
            alt_local = Path(self.config.model.path) / "whisper-small-public-safety-v2-FINAL"
            if alt_local.exists():
                return str(alt_local)
            alt_rel = Path("models") / "whisper-small-public-safety-v2-FINAL"
            if alt_rel.exists():
                return str(alt_rel)
            return "xxbubziexx/whisper-small-public-safety-v2-FINAL"

        # 7. If model_name is an explicit Hugging Face repo ID
        if "/" in self.model_name:
            return self.model_name

        # 8. Default fallback to string of model_path
        return str(self.model_path)
        
    def load_model(self):
        """Load Whisper model at startup (CPU or GPU)."""
        start_time = time.time()
        self.last_error = None
        
        # Determine device
        device_config = self.config.model.device.lower()
        
        if device_config == "cuda":
            if torch.cuda.is_available():
                self.device = "cuda"
                gpu_name = torch.cuda.get_device_name(0)
                logger.info(f"🎮 GPU detected: {gpu_name}")
                if sys.platform == "win32":
                    try:
                        torch.cuda.set_per_process_memory_fraction(0.85, device=0)
                    except Exception as frac_err:
                        logger.debug("set_per_process_memory_fraction skipped: %s", frac_err)
            else:
                logger.warning("⚠️ CUDA requested but not available, falling back to CPU")
                self.device = "cpu"
        else:
            self.device = "cpu"
            logger.info("💻 Using CPU for transcription")
        
        # Set PyTorch optimization flags for CPU
        if self.device == "cpu":
            # Use all available CPU cores unless config specifies fewer
            num_threads = self.config.model.workers
            if num_threads <= 0 or num_threads > CPU_COUNT:
                num_threads = CPU_COUNT
            
            # Intra-op parallelism (within operations)
            try:
                torch.set_num_threads(num_threads)
            except Exception as e:
                logger.debug("PyTorch set_num_threads skipped: %s", e)

            # Inter-op parallelism (between operations - must only be set once before parallel work starts)
            try:
                torch.set_num_interop_threads(max(1, num_threads // 2))
            except Exception as e:
                logger.debug("PyTorch set_num_interop_threads skipped: %s", e)

            # Optimize denormal numbers
            try:
                torch.set_flush_denormal(True)
            except Exception as e:
                logger.debug("PyTorch set_flush_denormal skipped: %s", e)
            
            # Set environment variables for additional optimization
            os.environ.setdefault('OMP_NUM_THREADS', str(num_threads))
            os.environ.setdefault('MKL_NUM_THREADS', str(num_threads))
            
            logger.info(f"⚙️ CPU optimization: {num_threads} threads (of {CPU_COUNT} available)")
        
        # Load model and processor
        load_target = self._resolve_model_target()
        logger.info(f"📦 Loading model: {self.model_name} (from: {load_target})")
        
        try:
            # 1. Load model weights first to inspect architecture and vocabulary
            self.model = WhisperForConditionalGeneration.from_pretrained(
                load_target,
                torch_dtype=torch.float16 if self.device == "cuda" else torch.float32,
                low_cpu_mem_usage=True
            )
            
            # 2. Determine whether model is English-only (vocab 51864) or Multilingual (vocab 51865)
            model_vocab = getattr(self.model.config, "vocab_size", 51864)
            is_multilingual = getattr(self.model.config, "is_multilingual", None)
            self.is_english_only = (
                (model_vocab == 51864)
                or (is_multilingual is False)
                or (".en" in self.model_name.lower())
                or (".en" in str(load_target).lower())
            )
            
            if self.is_english_only:
                if "base" in self.model_name.lower():
                    base_arch = "openai/whisper-base.en"
                elif "medium" in self.model_name.lower():
                    base_arch = "openai/whisper-medium.en"
                elif "tiny" in self.model_name.lower():
                    base_arch = "openai/whisper-tiny.en"
                else:
                    base_arch = "openai/whisper-small.en"
            else:
                if "base" in self.model_name.lower():
                    base_arch = "openai/whisper-base"
                elif "medium" in self.model_name.lower():
                    base_arch = "openai/whisper-medium"
                elif "large" in self.model_name.lower():
                    base_arch = "openai/whisper-large-v3"
                else:
                    base_arch = "openai/whisper-small"

            # 3. Load processor matching model architecture
            try:
                self.processor = WhisperProcessor.from_pretrained(load_target)
            except Exception as proc_err:
                logger.warning(
                    f"WhisperProcessor.from_pretrained failed for {load_target} ({proc_err}); "
                    "attempting component-wise fallback"
                )
                try:
                    from transformers import AutoFeatureExtractor, AutoTokenizer, WhisperTokenizer
                    fe = AutoFeatureExtractor.from_pretrained(load_target)
                    try:
                        tok = WhisperTokenizer.from_pretrained(load_target)
                    except Exception:
                        tok = AutoTokenizer.from_pretrained(load_target, use_fast=False)
                    self.processor = WhisperProcessor(feature_extractor=fe, tokenizer=tok)
                    logger.info(f"✅ Component-wise processor initialized successfully from {load_target}")
                except Exception as comp_err:
                    logger.warning(
                        f"Component initialization failed ({comp_err}); "
                        f"falling back to compatible base Whisper processor ({base_arch})"
                    )
                    self.processor = WhisperProcessor.from_pretrained(base_arch)

            # 4. Critical Token Alignment Guard: Ensure processor tokenizer vocabulary matches model vocabulary
            proc_vocab = len(self.processor.tokenizer)
            if proc_vocab != model_vocab:
                logger.warning(
                    f"⚠️ Tokenizer vocab size ({proc_vocab}) does not match model vocab size "
                    f"({model_vocab}). Swapping to {base_arch} to prevent token misalignment."
                )
                self.processor = WhisperProcessor.from_pretrained(base_arch)
            
            # Move model to device
            self.model.to(self.device)
            
            # Optimize for inference
            self.model.eval()
            
            # Enable inference mode optimizations
            if self.device == "cpu":
                # CPU optimizations
                torch.backends.cudnn.enabled = False
            else:
                # GPU optimizations
                torch.backends.cudnn.benchmark = True
                self.model.half()  # FP16 for GPU
            
            load_time = time.time() - start_time
            logger.info(f"✅ Model loaded successfully in {load_time:.1f}s")
            logger.info(f"📊 Device: {self.device.upper()}")
            
            return True
            
        except Exception as e:
            self.last_error = f"{type(e).__name__}: {e}"[:300]
            logger.error(f"❌ Failed to load model: {e}")
            return False
    
    def transcribe(self, audio_path: Path) -> Optional[Dict[str, Any]]:
        """
        Transcribe audio file using Whisper with chunking for long audio.
        
        Args:
            audio_path: Path to audio file
            
        Returns:
            Dict with transcript, confidence, language, processing_time
        """
        self.last_error = None
        if not self.model or not self.processor:
            self.last_error = "Whisper model not loaded"
            logger.error("❌ Model not loaded")
            return None

        # Reclaim any blocks still held from a previously reported (possibly
        # asynchronous) CUDA OOM before allocating for this file.
        self.release_gpu_memory()
        
        start_time = time.time()
        speech_only_audio_path = None  # Set when vad_save_speech_only and we wrote speech-only WAV
        
        # Whisper chunk settings from config
        CHUNK_LENGTH_S = self.config.advanced.chunk_length_s
        STRIDE_LENGTH_S = self.config.advanced.chunk_stride_s
        
        try:
            # Load audio with librosa (handles all formats)
            logger.info(f"🎵 Loading audio: {audio_path.name}")
            audio, sr = librosa.load(str(audio_path), sr=16000, mono=True)
            
            # Get audio duration
            duration = len(audio) / sr
            logger.info(f"⏱️ Duration: {duration:.2f}s")
            
            # VAD / silence trimming: gate (speech mode only) and optional chunking
            if self.config.transcription.vad_enabled:
                chunk_mode = getattr(
                    self.config.transcription, "vad_chunking_mode", "speech"
                ) or "speech"
                if self.config.transcription.vad_chunking_enabled and chunk_mode == "silence":
                    # VAD gate: skip Whisper if no speech detected
                    segments = self._get_speech_segments(audio, sr)
                    if segments is not None and len(segments) == 0:
                        processing_time = time.time() - start_time
                        logger.info(f"🔇 No speech detected (VAD), skipping Whisper — {VAD_REJECTED_TRANSCRIPT}")
                        return {
                            "transcript": VAD_REJECTED_TRANSCRIPT,
                            "language": "en",
                            "confidence": 0.0,
                            "duration": duration,
                            "processing_time": processing_time,
                        }
                    # Only cut out silence (keep everything above noise floor)
                    audio = self._get_silence_removed_audio(audio, sr)
                    logger.info(f"🔊 Silence removal: trimmed to {len(audio)/sr:.1f}s (above noise floor)")
                    if self.config.transcription.vad_save_speech_only:
                        fd, path = tempfile.mkstemp(suffix=".wav")
                        os.close(fd)
                        sf.write(path, audio, sr)
                        speech_only_audio_path = path
                        logger.info("💾 Wrote silence-trimmed WAV to temp for storage")
                else:
                    # Speech mode: VAD segments (or gate only)
                    segments = self._get_speech_segments(audio, sr)
                    if segments is not None and len(segments) == 0:
                        processing_time = time.time() - start_time
                        logger.info(f"🔇 No speech detected (VAD), skipping Whisper — {VAD_REJECTED_TRANSCRIPT}")
                        return {
                            "transcript": VAD_REJECTED_TRANSCRIPT,
                            "language": "en",
                            "confidence": 0.0,
                            "duration": duration,
                            "processing_time": processing_time,
                        }
                    if segments is not None and len(segments) > 0 and self.config.transcription.vad_chunking_enabled:
                        total_speech_s = sum(end - start for start, end in segments)
                        logger.info(f"🔊 VAD: {len(segments)} speech segment(s), {total_speech_s:.1f}s total — transcribing speech only")
                        pad = self.config.transcription.vad_segment_pad_s
                        parts = []
                        for start, end in segments:
                            s = max(0.0, start - pad)
                            e = min(duration, end + pad)
                            start_samp = int(s * sr)
                            end_samp = int(e * sr)
                            if end_samp > start_samp:
                                parts.append(audio[start_samp:end_samp])
                        if parts:
                            audio = np.concatenate(parts).astype(audio.dtype)
                            if self.config.transcription.vad_save_speech_only:
                                fd, path = tempfile.mkstemp(suffix=".wav")
                                os.close(fd)
                                sf.write(path, audio, sr)
                                speech_only_audio_path = path
                                logger.info("💾 Wrote speech-only WAV to temp for storage")
                    elif segments is not None and len(segments) > 0:
                        logger.info(f"🔊 VAD: {len(segments)} speech segment(s) — transcribing full file (chunking disabled)")
                # If segments is None (VAD error) in speech mode, fall through to full audio
            
            # Determine if chunking is needed (use current audio length, which may be VAD-trimmed)
            chunk_length_samples = CHUNK_LENGTH_S * sr
            stride_length_samples = STRIDE_LENGTH_S * sr
            audio_len = len(audio)

            logger.info("🔄 Transcribing (en)...")

            with torch.inference_mode():
                if audio_len <= chunk_length_samples:
                    transcript, confidence = self._transcribe_chunk(audio)
                else:
                    num_chunks = int(np.ceil((audio_len - chunk_length_samples) /
                                            (chunk_length_samples - stride_length_samples))) + 1
                    logger.info(f"📊 Processing {num_chunks} chunks...")

                    transcripts = []
                    confidences = []

                    for i in range(num_chunks):
                        start_sample = i * (chunk_length_samples - stride_length_samples)
                        end_sample = min(start_sample + chunk_length_samples, len(audio))
                        chunk = audio[start_sample:end_sample]

                        if len(chunk) < sr:
                            continue

                        chunk_text, chunk_conf = self._transcribe_chunk(chunk)
                        
                        if chunk_text:
                            transcripts.append(chunk_text)
                            confidences.append(chunk_conf)
                    
                    transcript = " ".join(transcripts)
                    confidence = sum(confidences) / len(confidences) if confidences else 0.0

            if self.device == "cuda" and torch.cuda.is_available():
                torch.cuda.empty_cache()
            
            processing_time = time.time() - start_time
            
            logger.info(f"✅ Transcription complete in {processing_time:.2f}s")
            logger.info(f"📝 Text: {transcript[:100]}{'...' if len(transcript) > 100 else ''}")
            logger.info(f"📊 Confidence: {confidence:.2%}")
            
            out = {
                "transcript": transcript,
                "language": "en",
                "confidence": confidence,
                "duration": duration,
                "processing_time": processing_time
            }
            if speech_only_audio_path is not None:
                out["speech_only_audio_path"] = speech_only_audio_path
            return out
            
        except Exception as e:
            self.last_error = f"{type(e).__name__}: {e}"[:300]
            if hasattr(e, "__traceback__") and e.__traceback__:
                traceback.clear_frames(e.__traceback__)
            if speech_only_audio_path is not None:
                safe_unlink(speech_only_audio_path)
            self.release_memory()
            if is_cuda_oom_error(e):
                logger.error(
                    "❌ Transcription failed: GPU out of memory. CUDA cache released; "
                    "consider lowering transcription.beam_size or setting model.device "
                    "to 'cpu'. (%s)", e
                )
            else:
                logger.error(f"❌ Transcription failed: {e}")
            return None
        finally:
            self.release_memory()
            if "audio" in locals():
                del audio
            if "parts" in locals():
                del parts

    def release_gpu_memory(self) -> None:
        """
        Return cached CUDA blocks to the driver and actively collect garbage.

        Called before every transcription and on every failure path. CUDA reports
        OOM asynchronously, so the error can surface at a later call site (e.g.
        the queue processor's await on the worker thread) after the engine has
        already returned. Without an unconditional reclaim the caching allocator
        keeps its reserved blocks, so every following file OOMs in turn and the
        ingest pipeline wedges. This is a no-op on CPU-only hosts and inside the
        mocked test environment.
        """
        try:
            gc.collect()
            if not torch.cuda.is_available():
                return
            torch.cuda.empty_cache()
        except Exception as e:
            logger.debug("CUDA cache release skipped: %s", e)

    def release_memory(self) -> None:
        """Release device VRAM and trim host heap memory back to the OS."""
        self.release_gpu_memory()
        if sys.platform.startswith("linux"):
            try:
                libc = ctypes.CDLL("libc.so.6")
                libc.malloc_trim(0)
            except Exception:
                pass

    def _build_gen_kwargs(self, beam_size: int, forced_decoder_ids=None) -> Dict[str, Any]:
        """
        Build generation kwargs for a single chunk.

        `output_scores=True` is REQUIRED and must not be dropped to save memory:
        transformers nulls out `sequences_scores` when output_scores is False
        (transformers/generation/utils.py: `if not output_scores:
        sequence_outputs["sequence_scores"] = None`). Beam search derives its
        confidence from `sequences_scores`, so omitting output_scores silently
        reports confidence 0.0 for every transmission.
        """
        gen_kwargs: Dict[str, Any] = {
            "num_beams": beam_size,
            "max_length": 448,
            "return_dict_in_generate": True,
            "output_scores": True,
        }
        # transformers>=5.0 rejects `forced_decoder_ids` as an unused model_kwarg;
        # pass `language`/`task` only for multilingual checkpoints that define lang_to_id/task_to_id.
        model_cfg = getattr(self.model, "config", None)
        gen_cfg = getattr(self.model, "generation_config", None)
        is_english_only = (
            bool(getattr(self, "is_english_only", False))
            or getattr(model_cfg, "vocab_size", 51865) == 51864
            or getattr(gen_cfg, "is_multilingual", None) is False
        )
        if not is_english_only and gen_cfg is not None:
            if isinstance(getattr(gen_cfg, "lang_to_id", None), dict) and isinstance(
                getattr(gen_cfg, "task_to_id", None), dict
            ):
                gen_kwargs["language"] = "en"
                gen_kwargs["task"] = "transcribe"
        return gen_kwargs

    def _transcribe_chunk(self, audio_chunk: np.ndarray, forced_decoder_ids=None,
                          beam_size: Optional[int] = None) -> tuple:
        """Transcribe a single audio chunk deterministically without silent fallbacks."""
        beam = self.config.transcription.beam_size if beam_size is None else beam_size
        beam = max(1, int(beam or 1))

        # Prepare inputs
        input_features = self.processor(
            audio_chunk,
            sampling_rate=16000,
            return_tensors="pt"
        ).input_features.to(device=self.device, dtype=self.model.dtype)        

        generated_ids = None
        try:
            try:
                generated_ids = self.model.generate(
                    input_features,
                    **self._build_gen_kwargs(beam, forced_decoder_ids)
                )
            except Exception as gen_err:
                if hasattr(gen_err, "__traceback__") and gen_err.__traceback__:
                    traceback.clear_frames(gen_err.__traceback__)
                self.release_gpu_memory()
                if is_cuda_oom_error(gen_err):
                    raise TranscriptionOutOfMemoryError(str(gen_err)) from gen_err
                raise

            # Decode
            transcript = self.processor.batch_decode(
                generated_ids.sequences,
                skip_special_tokens=True
            )[0].strip()
            
            # Confidence calculation (token-level probability)
            confidence = 0.0
            if hasattr(generated_ids, "sequences_scores") and generated_ids.sequences_scores is not None:
                # Beam search: length_penalty=1.0 equals avg_logprob; exp() gives geometric mean confidence
                raw_score = generated_ids.sequences_scores[0]
                if torch.isfinite(raw_score):
                    confidence = float(torch.clamp(torch.exp(raw_score), 0.0, 1.0).item())
            elif hasattr(generated_ids, "scores") and generated_ids.scores:
                # Greedy decoding (beam_size=1): sequences_scores is absent, derive from logits
                try:
                    transition_scores = self.model.compute_transition_scores(
                        generated_ids.sequences,
                        generated_ids.scores,
                        normalize_logits=True
                    )
                    if transition_scores.numel() > 0:
                        log_probs = transition_scores[0]
                        valid = log_probs[torch.isfinite(log_probs)]
                        if len(valid) > 0:
                            confidence = float(torch.clamp(torch.exp(valid.mean()), 0.0, 1.0).item())
                    del transition_scores
                except Exception as score_err:
                    logger.debug(f"Transition scores computation skipped: {score_err}")
            
            return transcript, confidence
        finally:
            if "input_features" in locals():
                del input_features
            if "generated_ids" in locals() and generated_ids is not None:
                del generated_ids

    
    def _get_silence_removed_audio(self, audio: np.ndarray, sr: int) -> np.ndarray:
        """
        Remove only long silence regions (below noise floor). Keeps everything above threshold.
        Returns concatenated audio with silence gaps replaced by short gaps.
        """
        threshold = self.config.transcription.silence_threshold
        min_silence_s = self.config.transcription.min_silence_duration_s
        gap_s = self.config.transcription.silence_gap_s
        frame_s = 0.05  # 50 ms frames
        frame_samples = int(sr * frame_s)
        n_frames = len(audio) // frame_samples
        if n_frames == 0:
            return audio
        # RMS per frame
        rms = np.array([
            np.sqrt(np.mean(audio[i * frame_samples:(i + 1) * frame_samples] ** 2))
            for i in range(n_frames)
        ])
        is_silence = rms < threshold
        # Find runs of silence (start_idx, end_idx) in frame indices
        silence_starts = np.where(np.diff(np.concatenate([[False], is_silence, [False]]).astype(int)) == 1)[0]
        silence_ends = np.where(np.diff(np.concatenate([[False], is_silence, [False]]).astype(int)) == -1)[0]
        gap_samples = int(sr * gap_s)
        parts = []
        prev_end_samp = 0
        for start_f, end_f in zip(silence_starts, silence_ends):
            dur_frames = end_f - start_f
            if dur_frames * frame_s < min_silence_s:
                continue  # keep short "silence" as content
            start_samp = start_f * frame_samples
            end_samp = min(end_f * frame_samples, len(audio))
            if start_samp > prev_end_samp:
                parts.append(audio[prev_end_samp:start_samp])
            parts.append(np.zeros(gap_samples, dtype=audio.dtype))
            prev_end_samp = end_samp
        if prev_end_samp < len(audio):
            parts.append(audio[prev_end_samp:])
        if not parts:
            return audio
        return np.concatenate(parts).astype(audio.dtype)

    def _get_speech_segments(self, audio: np.ndarray, sr: int) -> Optional[list]:
        """
        Run Silero VAD. Returns list of (start_sec, end_sec), or [] if no speech.
        Returns None if VAD unavailable or on error (caller falls back to full transcribe).
        """
        if not _SILERO_AVAILABLE:
            return None
        try:
            if self._vad_model is None:
                logger.info("🔊 Loading Silero VAD model (first use)...")
                self._vad_model, _ = torch.hub.load(
                    repo_or_dir="snakers4/silero-vad",
                    model="silero_vad",
                    force_reload=False,
                    trust_repo=True,
                )
                self._vad_model.eval()
            wav = torch.from_numpy(audio).float()
            threshold = self.config.transcription.vad_threshold
            speech_pad_ms = self.config.transcription.vad_speech_pad_ms
            min_speech_ms = self.config.transcription.vad_min_speech_duration_ms
            with torch.inference_mode():
                timestamps = get_speech_timestamps(
                    wav,
                    self._vad_model,
                    threshold=threshold,
                    sampling_rate=sr,
                    return_seconds=True,
                    speech_pad_ms=speech_pad_ms,
                    min_speech_duration_ms=min_speech_ms,
                )
                if hasattr(self._vad_model, "reset_states"):
                    self._vad_model.reset_states()
            del wav
            if not timestamps:
                return []
            return [(t["start"], t["end"]) for t in timestamps]
        except Exception as e:
            logger.warning(f"VAD failed: {e}")
            return None

    def unload_model(self):
        """Unload model from memory."""
        if self.model:
            del self.model
            del self.processor
            self.model = None
            self.processor = None
        self._vad_model = None
        if self.device == "cuda":
            torch.cuda.empty_cache()
        logger.info("🗑️ Model unloaded from memory")


# Global engine instance
_engine = None


def get_engine() -> TranscriptionEngine:
    """Get or create transcription engine instance."""
    global _engine
    if _engine is None:
        _engine = TranscriptionEngine()
    return _engine
