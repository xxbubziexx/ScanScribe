"""Multi-task ModernBERT model for joint NER and transmission Sequence Classification."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple, Union

try:
    import torch
    import torch.nn as nn
    import torch.nn.init as init
    from torch.nn import CrossEntropyLoss
    from transformers import ModernBertConfig
    from transformers.models.modernbert.modeling_modernbert import (
        ModernBertModel,
        ModernBertPredictionHead,
        ModernBertPreTrainedModel,
    )
    from transformers.utils import ModelOutput

    _MODERNBERT_AVAILABLE = isinstance(ModernBertPreTrainedModel, type) and isinstance(
        nn.Module, type
    )
except (ImportError, ModuleNotFoundError):
    torch = None  # type: ignore[assignment]
    nn = None  # type: ignore[assignment]
    init = None  # type: ignore[assignment]
    CrossEntropyLoss = None  # type: ignore[assignment]
    ModernBertConfig = object  # type: ignore[misc, assignment]
    ModernBertModel = None  # type: ignore[misc, assignment]
    ModernBertPredictionHead = None  # type: ignore[misc, assignment]
    ModernBertPreTrainedModel = object  # type: ignore[misc, assignment]
    ModelOutput = object  # type: ignore[misc, assignment]
    _MODERNBERT_AVAILABLE = False

CANONICAL_NER_ENTITY_TYPES: Tuple[str, ...] = (
    "ADDRESS",
    "EVT_TYPE",
    "LOC",
    "STATUS",
    "TIME",
    "UNIT",
)

CANONICAL_SEQ_LABELS: Tuple[str, ...] = (
    "DISPATCH_ACKNOWLEDGE",
    "DISPATCH_TO_UNIT",
    "INITIAL_DISPATCH",
    "NOISE_OR_GARBLED",
    "UNIT_ACKNOWLEDGE",
    "UNIT_TO_DISPATCH",
    "UNIT_TO_UNIT",
)


def is_modernbert_available() -> bool:
    """Return True if real PyTorch + transformers>=4.48.0 ModernBERT classes are loaded."""
    return _MODERNBERT_AVAILABLE


def build_bio_label_list(
    entity_types: Union[List[str], Tuple[str, ...]] = CANONICAL_NER_ENTITY_TYPES,
) -> List[str]:
    """Return sorted BIO label list with 'O' guaranteed at index 0."""
    tags = {"O"}
    for ent in entity_types:
        clean = str(ent).strip()
        if clean and clean != "O":
            tags.add(f"B-{clean}")
            tags.add(f"I-{clean}")
    return sorted(tags, key=lambda x: (x != "O", x))


@dataclass
class MultiTaskTokenSeqOutput(ModelOutput):  # type: ignore[misc]
    """Output container with loss, NER logits, and sequence classification logits."""

    loss: Optional[Any] = None
    ner_logits: Optional[Any] = None
    seq_logits: Optional[Any] = None


if _MODERNBERT_AVAILABLE:

    class ModernBertMultiTaskConfig(ModernBertConfig):  # type: ignore[misc]
        """Configuration for joint NER + Sequence Classification on ModernBERT."""

        model_type = "modernbert"

        def __init__(
            self,
            ner_id2label: Optional[Dict[str, str]] = None,
            ner_label2id: Optional[Dict[str, int]] = None,
            seq_id2label: Optional[Dict[str, str]] = None,
            seq_label2id: Optional[Dict[str, int]] = None,
            seq_loss_weight: float = 1.0,
            multitask_type: str = "modernbert_ner_seq",
            **kwargs,
        ) -> None:
            if ner_label2id is None and ner_id2label is None:
                bio = build_bio_label_list(CANONICAL_NER_ENTITY_TYPES)
                ner_label2id = {lbl: idx for idx, lbl in enumerate(bio)}
                ner_id2label = {str(idx): lbl for idx, lbl in enumerate(bio)}
            elif ner_label2id is None and ner_id2label is not None:
                ner_label2id = {str(lbl): int(idx) for idx, lbl in ner_id2label.items()}
            elif ner_id2label is None and ner_label2id is not None:
                ner_id2label = {str(idx): str(lbl) for lbl, idx in ner_label2id.items()}

            if seq_label2id is None and seq_id2label is None:
                seq_list = sorted(CANONICAL_SEQ_LABELS)
                seq_label2id = {lbl: idx for idx, lbl in enumerate(seq_list)}
                seq_id2label = {str(idx): lbl for idx, lbl in enumerate(seq_list)}
            elif seq_label2id is None and seq_id2label is not None:
                seq_label2id = {str(lbl): int(idx) for idx, lbl in seq_id2label.items()}
            elif seq_id2label is None and seq_label2id is not None:
                seq_id2label = {str(idx): str(lbl) for lbl, idx in seq_label2id.items()}

            self.ner_label2id: Dict[str, int] = {str(k): int(v) for k, v in (ner_label2id or {}).items()}
            self.ner_id2label: Dict[str, str] = {str(k): str(v) for k, v in (ner_id2label or {}).items()}
            self.seq_label2id: Dict[str, int] = {str(k): int(v) for k, v in (seq_label2id or {}).items()}
            self.seq_id2label: Dict[str, str] = {str(k): str(v) for k, v in (seq_id2label or {}).items()}
            self.seq_loss_weight: float = float(seq_loss_weight)
            self.multitask_type: str = str(multitask_type)

            kwargs.setdefault("num_labels", len(self.ner_label2id))
            super().__init__(**kwargs)

        @property
        def num_ner_labels(self) -> int:
            return len(self.ner_label2id)

        @property
        def num_seq_labels(self) -> int:
            return len(self.seq_label2id)

        def get_ner_id2label(self) -> Dict[int, str]:
            return {int(k): str(v) for k, v in self.ner_id2label.items()}

        def get_seq_id2label(self) -> Dict[int, str]:
            return {int(k): str(v) for k, v in self.seq_id2label.items()}


    class ModernBertForMultiTask(ModernBertPreTrainedModel):  # type: ignore[misc]
        """Shared ModernBERT encoder with joint NER token head and Sequence Classification head."""

        config_class = ModernBertMultiTaskConfig
        base_model_prefix = "model"

        def __init__(self, config: ModernBertMultiTaskConfig) -> None:
            super().__init__(config)
            self.config = config
            self.model = ModernBertModel(config)

            dropout_p = float(getattr(config, "classifier_dropout", 0.0) or 0.0)
            self.ner_head = ModernBertPredictionHead(config)
            self.ner_drop = nn.Dropout(dropout_p)
            self.ner_classifier = nn.Linear(config.hidden_size, config.num_ner_labels)

            self.seq_head = ModernBertPredictionHead(config)
            self.seq_drop = nn.Dropout(dropout_p)
            self.seq_classifier = nn.Linear(config.hidden_size, len(config.seq_label2id))

            self.post_init()

        @torch.no_grad()
        def _init_weights(self, module: nn.Module) -> None:
            super()._init_weights(module)
            if isinstance(module, ModernBertForMultiTask):
                std = float(self.config.hidden_size) ** -0.5
                cutoff_factor = getattr(self.config, "initializer_cutoff_factor", None) or 3.0
                for clf in (module.ner_classifier, module.seq_classifier):
                    init.trunc_normal_(
                        clf.weight,
                        mean=0.0,
                        std=std,
                        a=-cutoff_factor * std,
                        b=cutoff_factor * std,
                    )
                    if clf.bias is not None:
                        init.zeros_(clf.bias)

        def _pool_sequence(
            self,
            sequence_output: torch.Tensor,
            attention_mask: Optional[torch.Tensor],
        ) -> torch.Tensor:
            pooling = getattr(self.config, "classifier_pooling", "mean")
            if pooling == "cls":
                return sequence_output[:, 0]
            if attention_mask is None:
                mask = torch.ones(
                    sequence_output.shape[:2],
                    device=sequence_output.device,
                    dtype=sequence_output.dtype,
                )
            else:
                mask = attention_mask.to(dtype=sequence_output.dtype)
            mask_exp = mask.unsqueeze(-1)
            return (sequence_output * mask_exp).sum(dim=1) / mask_exp.sum(dim=1).clamp(min=1.0)

        def forward(
            self,
            input_ids: Optional[torch.LongTensor] = None,
            attention_mask: Optional[torch.Tensor] = None,
            position_ids: Optional[torch.Tensor] = None,
            inputs_embeds: Optional[torch.Tensor] = None,
            ner_labels: Optional[torch.LongTensor] = None,
            seq_labels: Optional[torch.LongTensor] = None,
            **kwargs,
        ) -> MultiTaskTokenSeqOutput:
            outputs = self.model(
                input_ids=input_ids,
                attention_mask=attention_mask,
                position_ids=position_ids,
                inputs_embeds=inputs_embeds,
                **kwargs,
            )
            sequence_output = outputs[0]

            ner_logits = self.ner_classifier(self.ner_drop(self.ner_head(sequence_output)))
            pooled = self._pool_sequence(sequence_output, attention_mask)
            seq_logits = self.seq_classifier(self.seq_drop(self.seq_head(pooled)))

            loss = None
            if ner_labels is not None or seq_labels is not None:
                # Keep graph-connected zero when both heads are masked in a batch.
                total_loss = 0.0 * (ner_logits.sum() + seq_logits.sum())

                if ner_labels is not None and (ner_labels != -100).any():
                    ner_loss_fct = CrossEntropyLoss(ignore_index=-100)
                    ner_loss = ner_loss_fct(
                        ner_logits.view(-1, self.ner_classifier.out_features),
                        ner_labels.view(-1),
                    )
                    total_loss = total_loss + ner_loss

                if seq_labels is not None and (seq_labels != -100).any():
                    seq_loss_fct = CrossEntropyLoss(ignore_index=-100)
                    seq_loss = seq_loss_fct(
                        seq_logits.view(-1, self.seq_classifier.out_features),
                        seq_labels.view(-1),
                    )
                    total_loss = total_loss + float(self.config.seq_loss_weight) * seq_loss

                loss = total_loss

            return MultiTaskTokenSeqOutput(
                loss=loss,
                ner_logits=ner_logits,
                seq_logits=seq_logits,
            )

else:

    class ModernBertMultiTaskConfig:  # type: ignore[no-redef]
        """Placeholder raising a clear error when ModernBERT is unavailable in transformers."""

        @classmethod
        def from_pretrained(cls, *args, **kwargs):
            raise RuntimeError("ModernBERT support requires transformers>=4.48.0")

        def __init__(self, *args, **kwargs) -> None:
            raise RuntimeError("ModernBERT support requires transformers>=4.48.0")


    class ModernBertForMultiTask:  # type: ignore[no-redef]
        """Placeholder raising a clear error when ModernBERT is unavailable in transformers."""

        @classmethod
        def from_pretrained(cls, *args, **kwargs):
            raise RuntimeError("ModernBERT support requires transformers>=4.48.0")

        def __init__(self, *args, **kwargs) -> None:
            raise RuntimeError("ModernBERT support requires transformers>=4.48.0")
