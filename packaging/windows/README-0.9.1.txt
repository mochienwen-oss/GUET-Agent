GUET Campus 0.9.1 — protected DashScope connectivity test

Start-CampusDashScope-091.cmd without arguments keeps the external model,
RAG, background memory and mail delivery off, as before. It uses this
Windows preview's own localhost PostgreSQL and the installed compatible
Python (D:\condaenvs\agent\python.exe on this Lenovo). No system setup is
performed. Do not open the bare EXE; keep runtime and win-unpacked together.

Start-CampusDashScope-091.cmd --test-dashscope is an explicit, separate test
run. It uses a disposable PostgreSQL and a synthetic school sign-in, not your
actual account. Use fixture-mfa with the existing synthetic credentials, not
your personal password. Only the fixed sentence 请只回答：连接成功 is allowed.
One actual request is attempted per run, only if you click Send. It may incur
a small provider charge; there are no automatic retries. The API only uses
the already-configured DashScope key (process variable or the named entry in
D:\guet-agent\.env). Never copy a key into this package, chat, or source files.
No history, personal identifiers, tools, school data, or files go upstream.

--verify-only checks the normal local launcher without starting a window,
external model, or official school authentication. This is not a general
live model switch. PostgreSQL 16.16 is included; Python dependencies still
come from the pre-existing local environment.
