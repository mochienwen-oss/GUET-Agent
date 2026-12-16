GUET Campus 0.9.3 - DashScope live desktop

Double-click Start-CampusValidated-093.cmd. Keep runtime and win-unpacked next to it.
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

Run Start-CampusValidated-093.cmd --verify-only for no-prompt TLS and local readiness.
It checks the protected API routes with a fresh temporary database and exits. This does not
verify vendor reachability or bill an inference call.


Campus validation coverage in this revision
- Full /api/chat's classroom workflow uses the classroom_slots_v1 contract, explicit
  dates and constraints, strict decode and checks before calling the existing campus
  service. The strict DashScope-format request and explicit compatibility fallback are
  exercised in the isolated fixture only, not enabled against the real model.
- The selected course-query workflow validates date/sync requests and renders the
  existing tool result on the server. It makes no model call. Guest/other account
  access is denied. The normal desktop's timetable page still uses its original route.
- The normal 0.9.3 live-chat launcher retains 0.9.2's outbound boundary: it sends only
  an expressly confirmed ordinary question. Real campus-classroom and timetable
  questions typed into live chat are not sent to DashScope or dispatched to the
  university from that chat. Use the existing campus features on their own screens.
- No real school account, production database, RAG, email or additional real vendor
  requests were used for validation. This build is local only, not deployed.
