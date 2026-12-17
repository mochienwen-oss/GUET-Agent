SAI / GUET Campus 0.9.0 - full local backend preview

On this Lenovo, double-click Start-CampusFull-090.cmd. Keep win-unpacked and
runtime in the same folder. Running the bare .exe does not start the backend.
This build does not replace any 0.8.11 package or profile.

The launcher uses the existing CPython environment D:\condaenvs\agent\python.exe.
It does not install packages. For another compatible Python environment set
GUET_FULL_PYTHON to its absolute python.exe path before launching. This Windows
preview includes the vetted PostgreSQL 16.16 executables and Python source, not
a portable Python interpreter or all Python dependencies for another PC.

The launcher starts only a private 127.0.0.1 PostgreSQL and the local HTTPS
application.app:app. On first launch it creates new local state under
%LOCALAPPDATA%\GUET-Campus-Full-090-Data; subsequent launches reuse only that
database. No existing PostgreSQL cluster, .env, old application data, system
service, or Windows trust store is reused or changed. Closing the client stops
the locally started API and database, preserving authorized conversation data.
Passwords and school verification codes are not stored in Electron. The
database's randomly generated local connection credentials stay in the private
state directory. Do not copy or share that directory.

Real-school mode keeps text-model inference, RAG/vector retrieval, background
memory jobs and real mail delivery off. School login/OTP and supported private
campus actions keep the established official flow and run only on your explicit
actions. Logged-out users cannot query or read history. The chat input shows
that the model is unavailable even though the complete chat API is connected.
Automated synthetic acceptance exercises original /api/chat SSE and
/api/conversations without contacting real school/model/mail services.

Run Start-CampusFull-090.cmd --verify-only to check a disposable database and
strict HTTPS without opening a window or contacting the school. Fresh-machine
compatibility and live school login are not covered.
