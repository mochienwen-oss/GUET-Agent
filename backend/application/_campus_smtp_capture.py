"""One SMTP transaction to an ephemeral loopback capture for synthetic QA only."""
from __future__ import annotations

import base64
import json
import socket

_SENDER = b'guet-preview@example.invalid'
_RECIPIENT = b'fixture@example.invalid'
_MAX = 131072


def capture(conn):
    conn.settimeout(5)
    source = conn.makefile('rb')
    stage = 0

    def reply(line):
        conn.sendall(line + b'\r\n')

    reply(b'220 localhost synthetic capture')
    for _ in range(10):
        line = source.readline(2049).rstrip(b'\r\n')
        if stage == 0 and line.upper().startswith((b'EHLO ', b'HELO ')):
            reply(b'250 localhost')
            stage = 1
        elif stage == 1 and line.lower() == b'mail from:<' + _SENDER + b'>':
            reply(b'250 accepted synthetic sender')
            stage = 2
        elif stage == 2 and line.lower() == b'rcpt to:<' + _RECIPIENT + b'>':
            reply(b'250 accepted synthetic mailbox')
            stage = 3
        elif stage == 3 and line.upper() == b'DATA':
            reply(b'354 send synthetic data')
            blob = bytearray()
            while True:
                payload = source.readline(2049)
                if payload == b'.\r\n':
                    break
                if not payload or len(payload) > 2048 or len(blob) + len(payload) > _MAX:
                    raise ValueError('invalid fixture message')
                blob.extend(payload[1:] if payload.startswith(b'..') else payload)
            reply(b'250 captured only')
            print(json.dumps({'kind': 'captured', 'mime': base64.b64encode(blob).decode('ascii')}), flush=True)
            stage = 4
        elif stage == 4 and line.upper() == b'QUIT':
            reply(b'221 complete')
            return
        else:
            reply(b'550 synthetic capture refused')
            raise ValueError('invalid fixture transport')


def main():
    with socket.socket(socket.AF_INET) as listener:
        listener.bind(('127.0.0.1', 0))
        listener.listen(1)
        listener.settimeout(6)
        print(json.dumps({'kind': 'ready', 'port': listener.getsockname()[1]}), flush=True)
        conn, remote = listener.accept()
        with conn:
            if remote[0] != '127.0.0.1':
                raise ValueError('loopback required')
            capture(conn)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError):
        raise SystemExit(1) from None
