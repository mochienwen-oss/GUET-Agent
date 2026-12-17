"""Local-only BGE-M3: CLS pool and L2 normalize; never truncate input."""
from __future__ import annotations

from functools import lru_cache
from hashlib import file_digest, sha256
import json
from pathlib import Path

DIMENSIONS = 1024
MAX_TOKENS = 8192
_CLS_RECIPE = b'bge-m3:xlm-roberta:cls:l2:fp32:v1:query-prefix-empty'
_FILES = ('config.json', 'sentence_bert_config.json', '1_Pooling/config.json',
          'tokenizer.json', 'tokenizer_config.json', 'special_tokens_map.json',
          'sentencepiece.bpe.model', 'pytorch_model.bin')
# This is the locally verified original BAAI/bge-m3 weight from revision
# 5617a9f61b028005a4858fdac845db406aefb181. Do not unpickle arbitrary weights.
_WEIGHT_SHA256 = 'b5e0ce3470abf5ef3831aa1bd5553b486803e83251590ab7ff35a117cf6aad38'


class EmbeddingUnavailable(ValueError):
    pass


def verified_model_path(path):
    candidate = Path(path)
    if not candidate.is_absolute():
        raise EmbeddingUnavailable('BGE model must be configured as an absolute local directory')
    root = candidate.resolve(strict=True)
    if not root.is_dir():
        raise EmbeddingUnavailable('BGE model directory missing')
    for name in _FILES:
        target = root / name
        if not target.is_file() or target.resolve(strict=True) != target:
            raise EmbeddingUnavailable('BGE model file missing or linked')
    if (root / 'model.safetensors').exists() or (root / 'pytorch_model.bin.index.json').exists():
        raise EmbeddingUnavailable('unexpected alternate weight artifact')
    return root


def _stat_signature(root):
    return tuple((file.stat().st_size, file.stat().st_mtime_ns, file.stat().st_ino)
                 for file in (root / item for item in _FILES))


@lru_cache(maxsize=2)
def _fingerprint(root, file_signature):
    h = sha256(_CLS_RECIPE)
    for name in _FILES:
        with (root / name).open('rb') as file:
            digest = file_digest(file, 'sha256').hexdigest()
        if name == 'pytorch_model.bin' and digest != _WEIGHT_SHA256:
            raise EmbeddingUnavailable('unexpected BGE-M3 weights')
        h.update(name.encode() + b'=' + digest.encode() + b'\n')
    if _stat_signature(root) != file_signature:
        raise EmbeddingUnavailable('BGE model changed while validating')
    model = json.loads((root / 'config.json').read_text(encoding='utf-8'))
    pooling = json.loads((root / '1_Pooling/config.json').read_text(encoding='utf-8'))
    sentence = json.loads((root / 'sentence_bert_config.json').read_text(encoding='utf-8'))
    if (model.get('model_type') != 'xlm-roberta' or model.get('hidden_size') != DIMENSIONS
            or pooling.get('pooling_mode_cls_token') is not True
            or any(value is True for key, value in pooling.items()
                   if key.startswith('pooling_mode_') and key != 'pooling_mode_cls_token')
            or sentence.get('max_seq_length') != MAX_TOKENS or sentence.get('do_lower_case')):
        raise EmbeddingUnavailable('BGE architecture/token policy mismatch')
    return h.hexdigest()


def model_fingerprint(path):
    root = verified_model_path(path)
    return _fingerprint(root, _stat_signature(root))


class LocalBGE:
    def __init__(self, path, device='cpu'):
        if device not in {'cpu', 'cuda'}:
            raise EmbeddingUnavailable('BGE device must be cpu or cuda')
        self.root = verified_model_path(path)
        self.fingerprint = model_fingerprint(self.root)
        try:
            import torch
            from transformers import AutoModel, AutoTokenizer
            if tuple(int(piece) for piece in torch.__version__.split('+')[0].split('.')[:2]) < (2, 6):
                raise EmbeddingUnavailable('Torch >= 2.6 is required for this pinned .bin artifact')
            if device == 'cuda' and not torch.cuda.is_available():
                raise EmbeddingUnavailable('configured BGE CUDA device unavailable')
            if device == 'cpu':
                torch.set_num_threads(min(torch.get_num_threads(), 4))
            self.tokenizer = AutoTokenizer.from_pretrained(
                str(self.root), local_files_only=True, trust_remote_code=False)
            self.model = AutoModel.from_pretrained(
                str(self.root), local_files_only=True, trust_remote_code=False,
                use_safetensors=False, weights_only=True).float().to(device).eval()
        except EmbeddingUnavailable:
            raise
        except Exception as exc:
            raise EmbeddingUnavailable('local BGE model could not load') from exc
        self.torch = torch
        self.device = device

    def encode(self, values):
        if not values or any(not isinstance(text, str) or not text.strip() for text in values):
            raise EmbeddingUnavailable('BGE input must be nonempty text')
        try:
            inputs = self.tokenizer(values, padding=True, truncation=False, return_tensors='pt')
            if inputs['input_ids'].shape[1] > MAX_TOKENS:
                raise EmbeddingUnavailable('BGE input exceeds tokenizer bound')
            with self.torch.inference_mode():
                output = self.model(**{key: value.to(self.device) for key, value in inputs.items()})
                rows = self.torch.nn.functional.normalize(output.last_hidden_state[:, 0].float(), dim=1)
                if rows.shape != (len(values), DIMENSIONS) or not self.torch.isfinite(rows).all().item():
                    raise EmbeddingUnavailable('invalid BGE vectors')
                return rows.cpu().tolist()
        except EmbeddingUnavailable:
            raise
        except Exception as exc:
            raise EmbeddingUnavailable('local BGE encoding failed') from exc

    def embed_query(self, query):
        return self.encode([query])[0]
