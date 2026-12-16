GUET Campus 0.9.2 - DashScope live desktop

Double-click Start-CampusDashScope-Live-092.cmd. Keep runtime and win-unpacked next to it.
Normal launch enables the existing Alibaba Cloud DashScope model deepseek-v4.1-flash-1017.
There is no model prompt at startup. Sign into your school account in the desktop app to chat.
Each question requires a fresh confirmation. Only the displayed current question is sent to
dashscope.aliyuncs.com; it may incur provider charges. No automatic history or tool/portal
data is sent. The client and server do not promise perfect detection of pasted sensitive text.
Avoid entering secrets, identity details, or private notes. Detected sensitive text is rejected.
Campus queries are not forwarded. The timetable and notification bell remain local school
features. RAG, SMTP and background model/memory jobs are off. No automatic external retry.

The launcher starts the packaged Electron app, the original FastAPI routes and a private
included PostgreSQL 16.16 on loopback. It does not install or expose a system service.
It uses the prepared CPython 3.11.15 environment at D:\condaenvs\agent\python.exe;
set GUET_FULL_PYTHON only if you already have an equivalent vetted environment.
The backend reads only DASHSCOPE_API_KEY from the named process variable or the original
D:\guet-agent\.env. Keep it private. Do not paste the key here or put it in llm-api.json.
No secret files are bundled. The approved public config and root certificates are bundled.
Its Windows profile and PostgreSQL data are independent of older versions; old conversations
and windows are not read, modified or migrated by opening this version.

Run Start-CampusDashScope-Live-092.cmd --verify-only for no-prompt TLS and local readiness.
It checks the protected API routes with a fresh temporary database and exits. This does not
verify vendor reachability or bill an inference call.
