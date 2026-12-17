# GUET Campus 0.9.7

Launch through `Start-Campus-097.cmd`. Keep `runtime` and `win-unpacked` next to it.
Exit the previous desktop build before starting this one. Application and PostgreSQL
data remain in their existing, separate Windows profile directories.

The campus conversation can return original public regulations sections. Lexical and
BGE-M3 ranks are fused locally. Policy search does not send the query, history, or
cards to a remote model. The experimental cloud evidence judge is not enabled.
Retrieval scores and exact excerpts are not proof that every card answers the
question. General chat retains the existing configured DashScope route. SMTP
and real-mode classroom lookup remain disabled as in 0.9.6.

For an isolated smoke test with no real API key, school traffic, or personal data,
run `Start-Campus-097.cmd --verify-only --synthetic-classroom-demo`.
The package build uses a clean approved tree, the validated 0.9.6 Python/PostgreSQL
runtime, the bundled local dependency directory, and hash-verified public index/model
files, as accepted by `stage_regulations_desktop.py`. GitHub source does not
include downloaded wheels, model weights, the bundled public index, or application data.
