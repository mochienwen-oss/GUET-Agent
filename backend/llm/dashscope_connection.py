"""The single trusted public DashScope connection used by the Windows preview."""
from hashlib import sha256
import json
from pathlib import Path
import re
import ssl
import stat


BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"
MODEL = "deepseek-v4.1-flash-1017"
ENV_KEY = "DASHSCOPE_API_KEY"
KEY_FILE = Path(r"D:\guet-agent\.env")
_PUBLIC_CA_SHA256 = "bb92c6ac31c92f4f553bffd6bf093db02c858c23e111b0b4df9bafa3fdbe00d1"
_KEY = re.compile(r"[A-Za-z0-9._~+/\-]{12,4096}=*")
_ASSIGN = re.compile(rb"(?:export[ \t]+)?DASHSCOPE_API_KEY[ \t]*=(.*)")


def make_tls():
    bundle = Path(__file__).resolve().parent / "resources" / "certifi-2026.11.20.pem"
    public = bundle.read_bytes()
    if sha256(public).hexdigest() != _PUBLIC_CA_SHA256:
        raise RuntimeError("dashscope_public_ca_integrity_failed")
    # The checked public roots only; no platform/proxy root and no validation bypass.
    return ssl.create_default_context(cadata=public.decode("ascii"))


def read_key(path, process_value, key_file=None):
    """Read just the named variable, after the public provider/endpoint was verified."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))["deepseek"]
        if (data["base_url"], data["model"], data["api_key_env"]) != (BASE_URL, MODEL, ENV_KEY):
            raise ValueError()
    except (OSError, ValueError, TypeError, KeyError):
        raise RuntimeError("dashscope_untrusted_config") from None
    if not process_value and key_file is not None:
        try:
            if (key_file.resolve(strict=True) != KEY_FILE
                    or key_file.stat(follow_symlinks=False).st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                raise RuntimeError("dashscope_key_path_not_trusted")
            count = 0
            with key_file.open("rb") as stream:
                for line in stream:
                    raw = line.removeprefix(b"\xef\xbb\xbf").strip()
                    match = _ASSIGN.fullmatch(raw)
                    if not match:
                        continue
                    count += 1
                    if count > 1:
                        raise RuntimeError("dashscope_key_ambiguous")
                    value = match[1].strip()
                    if value[:1] in (b"'", b'"') and value.endswith(value[:1]):
                        value = value[1:-1]
                    process_value = value.decode("ascii")
        except OSError:
            raise RuntimeError("dashscope_key_missing") from None
        except UnicodeError:
            raise RuntimeError("dashscope_key_invalid") from None
    if not isinstance(process_value, str) or not 12 <= len(process_value) <= 4096 or not _KEY.fullmatch(process_value):
        raise RuntimeError("dashscope_key_missing_or_invalid")
    return process_value
