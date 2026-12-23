"""Pinned, read-only local model assets for the model-free Windows desktop package."""
from hashlib import file_digest,sha256
import json
from pathlib import Path
import stat

MODE="guet-project-shared-bge-v1"
MODEL_ROOT=Path(r"D:\guet-agent\model")
RELEASE_MODEL_DIRS=frozenset({"bge-m3","rerank-m3"})
EXPECTED={
    'embedding_m3': {
        '1_Pooling/config.json': 'e54c164a07274f2eb45bb724f54a79d1efcc90c41573887cd9a29aeee0597352',
        'config.json': '26159e7ad065073448460117eb24b7a4572f6f4e78eadff65dc0a11c052449fa',
        'pytorch_model.bin': 'b5e0ce3470abf5ef3831aa1bd5553b486803e83251590ab7ff35a117cf6aad38',
        'sentence_bert_config.json': 'eb9b44b13c0f52a3b3685c3b1cbdea1ba8b04bea123b98f61610048940776eb1',
        'sentencepiece.bpe.model': 'cfc8146abe2a0488e9e2a0c56de7952f7c11ab059eca145a0a727afce0db2865',
        'special_tokens_map.json': '8c785abebea9ae3257b61681b4e6fd8365ceafde980c21970d001e834cf10835',
        'tokenizer.json': '21106b6d7dab2952c1d496fb21d5dc9db75c28ed361a05f5020bbba27810dd08',
        'tokenizer_config.json': 'a62b2b6784f990259fddef5f16388693a8043be4f69179e6a5257eeb3f9abac4'
    },
    'rerank_m3': {
        'config.json': '13dcd6c31d9fec9d1d8e158702072f62d7fa7d312a64b9fe057bec9a08cfe41a',
        'model.safetensors': 'd9e3e081faff1eefb84019509b2f5558fd74c1a05a2c7db22f74174fcedb5286',
        'sentencepiece.bpe.model': 'cfc8146abe2a0488e9e2a0c56de7952f7c11ab059eca145a0a727afce0db2865',
        'special_tokens_map.json': '8c785abebea9ae3257b61681b4e6fd8365ceafde980c21970d001e834cf10835',
        'tokenizer.json': '69564b696052886ed0ac63fa393e928384e0f8caada38c1f4864a9bfbf379c15',
        'tokenizer_config.json': '7e4c1cc848840aeccdd763458c18dd525eb0f795c992e00ebe9c28554e7db2d4'
    }
}
_MANIFEST_DIGEST=sha256(json.dumps(EXPECTED,sort_keys=True,separators=(",",":")).encode()).hexdigest()
_OPTIONAL={
    "embedding_m3":{".cache","onnx","colbert_linear.pt","sparse_linear.pt","modules.json","config_sentence_transformers.json"},
    "rerank_m3":{".cache"},
}


def stamp():
    return {"mode":MODE,"manifest_sha256":_MANIFEST_DIGEST}


def _state(path,directory=False):
    info=path.stat(follow_symlinks=False)
    if path.is_symlink() or getattr(info,"st_file_attributes",0)&getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",1024):
        raise RuntimeError("shared_model_reparse_path")
    if not (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)):
        raise RuntimeError("shared_model_invalid_path")
    return info.st_size,info.st_mtime_ns,info.st_ino


def _verify(base,expected):
    # Visit every ancestor before relying on its weight/config files.
    if not base.is_absolute():
        raise RuntimeError("shared_model_invalid_path")
    for folder in reversed((base,*base.parents)):
        _state(folder,True)
    for name,digests in expected.items():
        folder=base/name
        _state(folder,True)
        permitted={rel.split("/")[0] for rel in digests}|_OPTIONAL.get(name,set())
        if (set(p.name for p in folder.iterdir())-permitted):
            raise RuntimeError("shared_model_unexpected_files")
        for relative, expected_hash in digests.items():
            p=folder/relative
            if p.parent!=folder:
                _state(p.parent,True)
                names={str(x.relative_to(folder)).replace("\\","/") for x in p.parent.iterdir()}
                if names!={k for k in digests if k.startswith(p.parent.name+"/")}:
                    raise RuntimeError("shared_model_unexpected_files")
            signature=_state(p)
            with p.open("rb") as stream:
                actual=file_digest(stream,"sha256").hexdigest()
            if actual!=expected_hash or _state(p)!=signature:
                raise RuntimeError("shared_model_fingerprint_mismatch")
    return base/"embedding_m3",base/"rerank_m3"


def verified_models():
    """No download, network lookup, cwd fallback or bundled weight fallback."""
    try:
        return _verify(MODEL_ROOT,EXPECTED)
    except OSError as exc:
        raise RuntimeError("shared_model_missing") from exc
