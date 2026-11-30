"""培养方案人工复核控制台（本地工具，只写 curriculum_* 业务表）。

启动：
    python scripts/review_console/app.py
浏览器打开 http://127.0.0.1:8081/

二期能力（2026-11-10）：
  1. 审核日志 review_actions：每笔裁定记录 before/after，可一键撤销回退；
  2. 改判：已 verified 的行允许覆盖（allow_override），before 状态入日志；
  3. 批量安全闸：跨表/跨类别批量必须二次确认（confirm_mixed）；
  4. 推断解析修复：name → path("学科基础课程 / 数学与自然科学基础课程") → 路径前缀 → 末级名；
  5. 候选模块：推断命中 / 同表邻居多数票 / 课程类别同名；
  6. 上下文：同表相邻行、模块树（含改名）；
  7. 重置为待审：把人工裁定的行退回 pending，理由保留原文前缀，可撤销。
不改动生产代码，不碰 knowledge_chunks / documents 等结构表。
"""
import json
import time
import re
import sys
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
PLANS_DIR = ROOT / "guet数据文件" / "培养方案"
CACHE_DIR = ROOT / "run" / "review_console" / "cache"
ENV_PATH = ROOT / ".env"


def _db_url() -> str:
    for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if s.startswith("DATABASE_URL="):
            return s.split("=", 1)[1].strip()
    raise RuntimeError(".env 未找到 DATABASE_URL")


engine = create_engine(_db_url(), pool_pre_ping=True)

_TITLE_RE = re.compile(
    r"(\d{4})\s*级\s*([^\s（）()]{2,30}?)\s*(?:专业)?\s*"
    r"(?:[（(][^（）()]{1,20}[）)])?\s*培养方案")
_INFER_RE = re.compile(r"当前推断=([^；;，,。]+)")
_INHERIT_RE = re.compile(r"继承模块「([^」]+)」")


def _plan_files():
    mapping = {}
    for p in sorted(PLANS_DIR.glob("*.pdf")):
        m = _TITLE_RE.search(p.stem)
        if m:
            mapping.setdefault(m.group(2), p)
    return mapping


PLAN_FILES = _plan_files()
app = FastAPI(title="培养方案复核控制台")


# ---------- 管理员登录（复用后端 sessions / users，与 8080 同一套会话） ----------

import secrets

from fastapi import Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

COOKIE_NAME = "sai_session"
PUBLIC_PATHS = {"/login", "/api/login", "/favicon.ico"}


def _csrf_for(token: str) -> str:
    import hashlib
    import hmac
    return hmac.new(token.encode("ascii"), b"sai-csrf-v1", hashlib.sha256).hexdigest()


def _env_value(key: str, default: str = "") -> str:
    try:
        for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if s.startswith(key + "="):
                return s.split("=", 1)[1].strip()
    except Exception:
        pass
    return default


def _admin_creds():
    return _env_value("ADMIN_USERNAME", "admin"), _env_value("ADMIN_PASSWORD", "")


def ensure_admin() -> str:
    """确保管理员账号存在：库清空后首次启动按 .env 自动建立。"""
    from security.passwords import hash_password
    username, password = _admin_creds()
    with engine.begin() as c:
        row = c.execute(text("SELECT id, role FROM users WHERE username=:u"),
                        {"u": username}).first()
        if row is None:
            if not password:
                raise RuntimeError(
                    "ADMIN_PASSWORD 未配置：拒绝用空口令创建管理员账号。")
            c.execute(text(
                "INSERT INTO users (username, password_hash, name, role, auth_source, created_at) "
                "VALUES (:u,:p,:n,'admin','local', now())"),
                {"u": username, "p": hash_password(password), "n": "管理员"})
        elif row.role != "admin":
            c.execute(text("UPDATE users SET role='admin' WHERE id=:i"), {"i": row.id})
    return username


def _session_user(request: Request):
    token = request.cookies.get(COOKIE_NAME, "")
    if not token:
        return None
    rows = _rows(
        "SELECT u.id, u.username, u.role FROM sessions s JOIN users u ON u.id=s.user_id "
        "WHERE s.token=:t AND s.created_at > now() - interval '24 hours'", {"t": token})
    if not rows:
        return None
    return rows[0] if rows[0]["role"] == "admin" else None


@app.middleware("http")
async def _auth_guard(request: Request, call_next):
    path = request.url.path
    if path in PUBLIC_PATHS:
        return await call_next(request)
    user = _session_user(request)
    if user is None:
        if path.startswith("/api/"):
            return JSONResponse({"detail": "未登录或非管理员"}, status_code=401)
        return RedirectResponse("/login", status_code=302)
    request.state.user = user
    return await call_next(request)


class _LoginBody(BaseModel):
    username: str
    password: str


_LOGIN_HTML = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<title>登录 · 数据入库复核台</title>
<style>
*{box-sizing:border-box}body{margin:0;height:100vh;display:flex;align-items:center;justify-content:center;
background:#f4f6f9;font:14px/1.6 -apple-system,"Segoe UI","Microsoft YaHei",sans-serif;color:#1f2937}
.card{width:340px;background:#fff;border:1px solid #e5e8ee;border-radius:12px;padding:26px 24px;
box-shadow:0 6px 24px rgba(20,30,50,.06)}
h1{margin:0 0 4px;font-size:17px}p.sub{margin:0 0 18px;color:#6b7280;font-size:12px}
label{display:block;font-size:12px;color:#6b7280;margin:12px 0 5px}
input{width:100%;padding:9px 11px;border:1px solid #d8dde5;border-radius:8px;font-size:14px;outline:none}
input:focus{border-color:#3b82f6;box-shadow:0 0 0 3px rgba(59,130,246,.12)}
button{width:100%;margin-top:18px;padding:10px;border:0;border-radius:8px;background:#1f6feb;color:#fff;
font-size:14px;font-weight:600;cursor:pointer}button:disabled{opacity:.6;cursor:default}
.err{margin-top:12px;color:#b42318;font-size:12px;min-height:16px}
</style></head><body><form class="card" id="f">
<h1>数据入库复核台</h1><p class="sub">仅管理员可进入；与后端使用同一套账号</p>
<label>用户名</label><input id="u" autocomplete="username" autofocus>
<label>密码</label><input id="p" type="password" autocomplete="current-password">
<button id="b">登录</button><div class="err" id="e"></div></form>
<script>
document.getElementById('f').onsubmit = async (ev) => {
  ev.preventDefault();
  const b = document.getElementById('b'), e = document.getElementById('e');
  b.disabled = true; e.textContent = '';
  try {
    const r = await fetch('/api/login', {method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({username: document.getElementById('u').value.trim(),
                            password: document.getElementById('p').value})});
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.detail || '登录失败');
    location.href = '/';
  } catch (err) { e.textContent = err.message; b.disabled = false; }
};
</script></body></html>"""


@app.get("/login")
def login_page():
    return HTMLResponse(_LOGIN_HTML)


@app.post("/api/login")
def do_login(body: _LoginBody):
    from security.passwords import verify_password
    rows = _rows("SELECT id, username, password_hash, role FROM users WHERE username=:u",
                 {"u": body.username.strip()})
    if (not rows or not rows[0]["password_hash"]
            or not verify_password(body.password, rows[0]["password_hash"])):
        raise HTTPException(401, "用户名或密码错误")
    if rows[0]["role"] != "admin":
        raise HTTPException(403, "该账号不是管理员，无法进入复核台")
    token = secrets.token_hex(32)
    with engine.begin() as c:
        c.execute(text("INSERT INTO sessions (token, user_id, created_at) "
                       "VALUES (:t,:u, now())"), {"t": token, "u": rows[0]["id"]})
    resp = JSONResponse({"user": rows[0]["username"], "csrf_token": _csrf_for(token)})
    resp.set_cookie(COOKIE_NAME, token, max_age=86400, httponly=True, samesite="lax", path="/")
    return resp


@app.post("/api/logout")
def do_logout(request: Request):
    token = request.cookies.get(COOKIE_NAME, "")
    if token:
        with engine.begin() as c:
            c.execute(text("DELETE FROM sessions WHERE token=:t"), {"t": token})
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(COOKIE_NAME, path="/")
    return resp


@app.get("/api/me")
def me(request: Request):
    return request.state.user


def _rows(sql, params=None):
    with engine.connect() as c:
        return [dict(r._mapping) for r in c.execute(text(sql), params or {})]


def _ph(names):
    """生成 (:n0,:n1,...) 占位符串。"""
    return "(" + ",".join(":" + n for n in names) + ")"


def _numbered(values, prefix="v"):
    names = ["%s%d" % (prefix, i) for i in range(len(values))]
    return names, dict(zip(names, values))


def _path_list(v):
    if v is None:
        return []
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except Exception:
            return []
    return list(v)


def _jsonv(v):
    if isinstance(v, str):
        try:
            return json.loads(v)
        except Exception:
            return v
    return v


# ---------- 审核日志表 ----------

_ACTIONS_READY = False


def _ensure_actions():
    global _ACTIONS_READY
    if _ACTIONS_READY:
        return
    with engine.begin() as c:
        c.execute(text(
            "CREATE TABLE IF NOT EXISTS review_actions ("
            " id serial PRIMARY KEY,"
            " ts timestamptz NOT NULL DEFAULT now(),"
            " op text NOT NULL,"
            " plan_id integer,"
            " target text,"
            " before jsonb,"
            " after jsonb,"
            " rationale text,"
            " undone boolean NOT NULL DEFAULT false,"
            " undo_of integer)"))
        c.execute(text("CREATE INDEX IF NOT EXISTS ix_review_actions_plan "
                       "ON review_actions (plan_id, id DESC)"))
    _ACTIONS_READY = True


def _log(c, op, plan_id, target, before, after, rationale):
    return c.execute(text(
        "INSERT INTO review_actions (op, plan_id, target, before, after, rationale) "
        "VALUES (:op, :p, :t, CAST(:b AS jsonb), CAST(:a AS jsonb), :r) RETURNING id"),
        {"op": op, "p": plan_id, "t": target,
         "b": json.dumps(before, ensure_ascii=False, default=str),
         "a": json.dumps(after, ensure_ascii=False, default=str),
         "r": rationale}).scalar()


# ---------- 模块索引与推断解析 ----------

def _module_index(mods):
    by_name, by_path, by_leaf = {}, {}, {}
    for m in mods:
        p = _path_list(m["path"])
        by_name.setdefault(m["name"], []).append(m["id"])
        if p:
            by_path.setdefault(" / ".join(p), []).append(m["id"])
        if len(p) > 1:
            by_leaf.setdefault(p[-1], []).append(m["id"])
    return {"name": by_name, "path": by_path, "leaf": by_leaf}


def _norm(s):
    return re.sub(r"\s+", " ", (s or "")).strip()


def _raw_inferred(reason):
    m = _INFER_RE.search(reason or "") or _INHERIT_RE.search(reason or "")
    return m.group(1).strip() if m else ""


def _resolve_inferred(maps, raw):
    """返回 (raw, ids, state)；state ∈ ok / ambiguous / none。"""
    raw = _norm(raw)
    if not raw:
        return raw, [], "none"
    for key in ("name", "path"):
        ids = maps[key].get(raw, [])
        if ids:
            return raw, ids, ("ok" if len(ids) == 1 else "ambiguous")
    # 路径前缀/扩展：理由里的推断名可能被逗号截断，或模块路径是它的前缀
    hits = []
    for path, ids in maps["path"].items():
        p = _norm(path)
        if not p:
            continue
        if p.startswith(raw) or raw.startswith(p):
            hits.extend(ids)
    if hits:
        uniq = sorted(set(hits))
        return raw, uniq, ("ok" if len(uniq) == 1 else "ambiguous")
    if " / " in raw:
        leaf = raw.split(" / ")[-1]
        ids = maps["leaf"].get(leaf, []) or maps["name"].get(leaf, [])
        if ids:
            return raw, ids, ("ok" if len(ids) == 1 else "ambiguous")
    return raw, [], "none"


# ---------- 学分对账（与 batch_qa v2 同语义的内存版） ----------

def _audit_plans(plan_ids=None):
    plans = _rows("SELECT id, major_name FROM curriculum_plans" +
                  (" WHERE id IN " + _ph(["p%d" % i for i in range(len(plan_ids))])
                   if plan_ids else "") + " ORDER BY id",
                  {("p%d" % i): pid for i, pid in enumerate(plan_ids or [])})
    if not plans:
        return {}
    ids = [p["id"] for p in plans]
    names = ["p%d" % i for i in range(len(ids))]
    inph = _ph(names)
    mods = _rows("SELECT id, plan_id, name, path FROM curriculum_modules "
                 "WHERE plan_id IN " + inph, dict(zip(names, ids)))
    reqs = _rows("SELECT id, plan_id, module_id, amount FROM module_requirements "
                 "WHERE plan_id IN " + inph + " AND requirement_type='required_credits' "
                 "AND module_id IS NOT NULL AND amount IS NOT NULL",
                 dict(zip(names, ids)))
    courses = _rows("SELECT plan_id, module_id, credits, review_status, is_required "
                    "FROM plan_courses WHERE plan_id IN " + inph,
                    dict(zip(names, ids)))
    out = {}
    for p in plans:
        pid = p["id"]
        pmods = [m for m in mods if m["plan_id"] == pid]
        by_id = {m["id"]: m for m in pmods}
        entries = []
        groups = {}
        for m in pmods:
            groups.setdefault(m["name"], []).append(m["id"])
        for name, mids in groups.items():
            if len(mids) > 1:
                entries.append({"kind": "duplicate_module", "module": name,
                                "detail": "同方案内同名模块 %d 个（id=%s）"
                                          % (len(mids), ",".join(map(str, mids)))})
        pc = [c for c in courses if c["plan_id"] == pid]
        for rq in [r for r in reqs if r["plan_id"] == pid]:
            mod = by_id.get(rq["module_id"])
            if mod is None:
                continue
            prefix = _path_list(mod["path"])
            subtree = {m["id"] for m in pmods
                       if _path_list(m["path"])[:len(prefix)] == prefix}
            subtree.add(mod["id"])
            sub = [c for c in pc if c["module_id"] in subtree]
            verified = [c for c in sub if c["review_status"] == "verified"]
            actual = sum(float(c["credits"] or 0) for c in verified)
            required = float(rq["amount"])
            if abs(actual - required) < 0.01:
                continue
            n_elective = sum(1 for c in verified if c["is_required"] is False)
            kind = ("suspect_gap" if actual < required
                    else ("info_over" if n_elective else "suspect_over"))
            entries.append({"kind": kind, "module": mod["name"],
                            "required": required,
                            "verified_sum": round(actual, 2),
                            "n_verified": len(verified),
                            "n_pending": len(sub) - len(verified)})
        out[pid] = {"major": p["major_name"], "entries": entries,
                    "suspects": [e for e in entries if e["kind"] != "info_over"]}
    return out


# ---------- 页面 ----------

@app.get("/")
def index():
    return FileResponse(Path(__file__).parent / "console.html")


# ---------- 概览与清单 ----------

@app.get("/api/overview")
def overview():
    plans = _rows("SELECT id, major_name, admission_year FROM curriculum_plans "
                  "ORDER BY id")
    pend = {r["plan_id"]: r["n"] for r in _rows(
        "SELECT plan_id, COUNT(*) AS n FROM plan_courses "
        "WHERE review_status='pending' GROUP BY plan_id")}
    stat = {r["plan_id"]: r for r in _rows(
        "SELECT plan_id, COUNT(*) AS total, "
        " COUNT(*) FILTER (WHERE review_status='verified') AS verified, "
        " COUNT(*) FILTER (WHERE verification_source='human_review') AS human "
        "FROM plan_courses GROUP BY plan_id")}
    dup = {r["plan_id"]: r["n"] for r in _rows(
        "SELECT plan_id, COUNT(*) AS n FROM (SELECT plan_id FROM curriculum_modules "
        "GROUP BY plan_id, name HAVING COUNT(*)>1) t GROUP BY plan_id")}
    rulesp = {r["plan_id"]: r["n"] for r in _rows(
        "SELECT plan_id, COUNT(*) AS n FROM curriculum_rules "
        "WHERE review_status='pending' GROUP BY plan_id")}
    scopep = {r["plan_id"]: r["n"] for r in _rows(
        "SELECT plan_id, COUNT(*) AS n FROM module_requirements "
        "WHERE review_status='pending' OR scope='unknown' GROUP BY plan_id")}
    audits = _audit_plans()
    rows = []
    for p in plans:
        pid = p["id"]
        a = audits.get(pid, {"suspects": []})
        s = stat.get(pid, {"total": 0, "verified": 0, "human": 0})
        rows.append({"plan_id": pid, "major": p["major_name"],
                     "year": p["admission_year"],
                     "pending_courses": pend.get(pid, 0),
                     "total_courses": s["total"],
                     "verified_courses": s["verified"],
                     "human_courses": s["human"],
                     "duplicate_modules": dup.get(pid, 0),
                     "pending_rules": rulesp.get(pid, 0),
                     "scope_open": scopep.get(pid, 0),
                     "audit_suspects": len(a["suspects"])})
    return {"plans": rows,
            "totals": {"plans": len(rows),
                       "total_courses": sum(r["total_courses"] for r in rows),
                       "verified_courses": sum(r["verified_courses"] for r in rows),
                       "human_courses": sum(r["human_courses"] for r in rows),
                       "pending_courses": sum(r["pending_courses"] for r in rows),
                       "duplicate_modules": sum(r["duplicate_modules"] for r in rows),
                       "pending_rules": sum(r["pending_rules"] for r in rows),
                       "scope_open": sum(r["scope_open"] for r in rows),
                       "audit_suspects": sum(r["audit_suspects"] for r in rows)}}


@app.get("/api/plans/{pid}/modules")
def plan_modules(pid: int):
    rows = _rows(
        "SELECT m.id, m.name, m.path, m.parent_id, m.source_page, "
        " (SELECT COUNT(*) FROM plan_courses pc WHERE pc.module_id=m.id) AS n_courses, "
        " (SELECT COUNT(*) FROM plan_courses pc WHERE pc.module_id=m.id "
        "   AND pc.review_status='verified') AS n_verified, "
        " (SELECT COUNT(*) FROM module_requirements mr WHERE mr.module_id=m.id) AS n_reqs, "
        " (SELECT COUNT(*) FROM curriculum_modules ch WHERE ch.parent_id=m.id) AS n_children "
        "FROM curriculum_modules m WHERE m.plan_id=:p ORDER BY m.id", {"p": pid})
    for r in rows:
        r["depth"] = max(0, len(_path_list(r["path"])) - 1)
        r["path"] = " / ".join(_path_list(r["path"]))
    return rows


def _pending_courses(pid):
    rows = _rows(
        "SELECT pc.id, pc.course_code, pc.course_name, pc.credits, pc.course_category, "
        "pc.course_nature, pc.semester_raw, pc.source_page, pc.review_reason, "
        "pc.verification_source, pc.raw_cells, pc.module_id, pc.table_id, pc.row_id, "
        " (SELECT COUNT(*) FROM plan_courses x WHERE x.plan_id=pc.plan_id "
        "   AND x.course_code=pc.course_code) AS code_rows, "
        " (SELECT COUNT(*) FROM plan_courses x WHERE x.plan_id=pc.plan_id "
        "   AND x.course_code=pc.course_code AND x.review_status='verified') AS code_verified "
        "FROM plan_courses pc WHERE pc.plan_id=:p AND pc.review_status='pending' "
        "ORDER BY pc.source_page, pc.id", {"p": pid})
    mods = _rows("SELECT id, name, path FROM curriculum_modules WHERE plan_id=:p "
                 "ORDER BY id", {"p": pid})
    name_by_id = {m["id"]: m["name"] for m in mods}
    path_by_id = {m["id"]: " / ".join(_path_list(m["path"])) for m in mods}
    maps = _module_index(mods)
    tids = sorted({r["table_id"] for r in rows if r["table_id"]})
    neigh = {}
    if tids:
        names, params = _numbered(tids, "t")
        params["p"] = pid
        for nr in _rows("SELECT table_id, module_id, COUNT(*) AS n FROM plan_courses "
                        "WHERE plan_id=:p AND table_id IN " + _ph(names) +
                        " AND module_id IS NOT NULL GROUP BY table_id, module_id",
                        params):
            neigh.setdefault(nr["table_id"], []).append(nr)
    for r in rows:
        raw, ids, state = _resolve_inferred(maps, _raw_inferred(r["review_reason"]))
        r["inferred_raw"] = raw
        r["inferred_state"] = state
        r["inferred_module_id"] = ids[0] if state == "ok" else None
        r["inferred_ids"] = ids
        r["inferred_ambiguous"] = state == "ambiguous"
        r["row_key"] = r["row_id"] or ""
        cands, seen = [], set()
        if state == "ok" and ids[0] in name_by_id:
            cands.append({"module_id": ids[0], "name": name_by_id[ids[0]],
                          "path": path_by_id.get(ids[0], ""), "why": "推断命中",
                          "score": 100})
            seen.add(ids[0])
        for nr in sorted(neigh.get(r["table_id"], []), key=lambda x: -x["n"])[:3]:
            if nr["module_id"] in seen:
                continue
            cands.append({"module_id": nr["module_id"],
                          "name": name_by_id.get(nr["module_id"], "?"),
                          "path": path_by_id.get(nr["module_id"], ""),
                          "why": "同表 %d 行已归" % nr["n"],
                          "score": 50 + nr["n"]})
            seen.add(nr["module_id"])
        cat = (r["course_category"] or "").strip()
        if cat:
            for m in mods:
                if m["id"] in seen:
                    continue
                p = _path_list(m["path"])
                if m["name"] == cat or (p and p[-1] == cat):
                    cands.append({"module_id": m["id"], "name": m["name"],
                                  "path": path_by_id.get(m["id"], ""),
                                  "why": "类别同名", "score": 60})
                    seen.add(m["id"])
        cands.sort(key=lambda x: -x["score"])
        r["candidates"] = cands[:3]
    return rows


def _human_rows(pid):
    rows = _rows(
        "SELECT pc.id, pc.course_code, pc.course_name, pc.credits, pc.course_category, "
        "pc.module_id, m.name AS module_name, m.path AS module_path, pc.source_page, "
        "pc.review_reason, pc.table_id, pc.row_id "
        "FROM plan_courses pc LEFT JOIN curriculum_modules m ON m.id=pc.module_id "
        "WHERE pc.plan_id=:p AND pc.verification_source='human_review' "
        "ORDER BY pc.id DESC", {"p": pid})
    for r in rows:
        r["module_path"] = " / ".join(_path_list(r["module_path"]))
    return rows


SUGGEST_PARENT = {
    "集中性实践环节": "实践教学课程",
    "专业限选课程": "专业教育课程",
    "思维模块课程": "通识必修课程",
    "四史教育": "通识必修课程",
    "专业类基础课程": "学科基础课程",
    "独立设置的实验课程": "实践教学课程",
    "大学英语3、大学英语4、高阶替换课程": "大学英语课程",
    "专创融合模块": "实践教学课程",
    "思想政治理论课程": "通识必修课程",
    "不计学分课程": "实践教学课程",
    "大学生体质测试": "大学体育课程",
    "专业核心课程": "专业教育课程",
    "专业任选": "多元化教育课程",
}


@app.get("/api/level_audit")
def level_audit(plan_id: int = None):
    """层级体检：找出“名字是二级模块却挂在根”的模块，并给出跨方案多数派父名。"""
    roots = _rows(
        "SELECT m.id, m.plan_id, m.name, m.source_page, "
        " (SELECT COUNT(*) FROM plan_courses pc WHERE pc.module_id=m.id) AS n_courses, "
        " (SELECT COUNT(*) FROM plan_courses pc WHERE pc.module_id=m.id "
        "   AND pc.review_status='verified') AS n_verified "
        "FROM curriculum_modules m WHERE jsonb_array_length(m.path)=1 ORDER BY m.id")
    gmap = {}
    for r in roots:
        par = SUGGEST_PARENT.get(r["name"])
        if not par:
            continue
        g = gmap.setdefault(r["name"], {"name": r["name"], "suggest_parent": par,
                                        "modules": 0, "plans": 0, "courses": 0,
                                        "_plans": set()})
        g["modules"] += 1
        g["_plans"].add(r["plan_id"])
        g["courses"] += r["n_courses"] or 0
    glist = []
    for g in gmap.values():
        g["plans"] = len(g.pop("_plans"))
        glist.append(g)
    glist.sort(key=lambda x: -x["courses"])
    out = {"global": glist,
           "totals": {"suspect_modules": sum(g["modules"] for g in glist),
                      "suspect_courses": sum(g["courses"] for g in glist)}}
    if plan_id is None:
        return out
    mods = _rows("SELECT id, name, path FROM curriculum_modules WHERE plan_id=:p",
                 {"p": plan_id})
    by_name = {}
    for m in mods:
        by_name.setdefault(m["name"], []).append(m)
    plan = []
    for r in roots:
        if r["plan_id"] != plan_id:
            continue
        par = SUGGEST_PARENT.get(r["name"])
        if not par:
            continue
        cands = sorted(by_name.get(par, []), key=lambda x: len(_path_list(x["path"])))
        tgt = cands[0] if cands else None
        plan.append({"module_id": r["id"], "name": r["name"],
                     "n_courses": r["n_courses"], "n_verified": r["n_verified"],
                     "suggest_parent": par,
                     "target_id": tgt["id"] if tgt else None,
                     "target_path": " / ".join(_path_list(tgt["path"])) if tgt else None})
    plan.sort(key=lambda x: -x["n_courses"])
    out.update({"plan_id": plan_id, "plan": plan,
                "plan_totals": {"suspects": len(plan),
                                "fixable": len([x for x in plan if x["target_id"]]),
                                "courses": sum(x["n_courses"] for x in plan)}})
    return out


def _requirement_rows(pid):
    """表内说明行清单：带当前挂载模块、候选模块与结构建议。"""
    mods = _rows("SELECT id, name, path FROM curriculum_modules WHERE plan_id=:p "
                 "ORDER BY id", {"p": pid})
    label = ("要求学分", "要求子模块", "备注", "小计", "合计", "说明")
    for m in mods:
        m["path_text"] = " / ".join(_path_list(m["path"]))
    rows = _rows(
        "SELECT mr.id, mr.raw_text, mr.amount, mr.requirement_type, mr.scope, "
        "mr.module_id, mr.table_id, mr.source_page AS page, mr.review_status, "
        "mr.review_reason, mr.note_id "
        "FROM module_requirements mr WHERE mr.plan_id=:p "
        "ORDER BY (mr.module_id IS NULL) DESC, mr.source_page, mr.id", {"p": pid})
    by_name = {}
    for m in mods:
        by_name.setdefault(m["name"], []).append(m)
    for r in rows:
        mod = next((m for m in mods if m["id"] == r["module_id"]), None)
        r["module_name"] = mod["name"] if mod else None
        r["module_path"] = mod["path_text"] if mod else None
        r["has_module"] = r["module_id"] is not None
        raw = (r["raw_text"] or "").split(" / ")[0].strip()
        sug = None
        if raw and not any(raw.startswith(x) for x in label):
            hits = by_name.get(raw) or []
            if len(hits) == 1:
                sug = hits[0]
        r["suggest_module_id"] = sug["id"] if sug else None
        r["suggest_module_name"] = sug["name"] if sug else None
        r["raw_head"] = (r["raw_text"] or "")[:120]
    return rows


@app.get("/api/plans/{pid}/items")
def plan_items(pid: int, kind: str):
    if kind == "pending_courses":
        return _pending_courses(pid)
    if kind == "human_reviewed":
        return _human_rows(pid)
    if kind == "duplicate_modules":
        return _rows(
            "SELECT m.id, m.name, m.path, "
            "(SELECT COUNT(*) FROM plan_courses pc WHERE pc.module_id=m.id) AS courses, "
            "(SELECT COALESCE(SUM(pc.credits),0) FROM plan_courses pc "
            " WHERE pc.module_id=m.id AND pc.review_status='verified') AS credits, "
            "(SELECT COUNT(*) FROM module_requirements mr WHERE mr.module_id=m.id) AS reqs "
            "FROM curriculum_modules m WHERE m.plan_id=:p AND m.name IN "
            "(SELECT name FROM curriculum_modules WHERE plan_id=:p "
            " GROUP BY name HAVING COUNT(*)>1) ORDER BY m.name, m.id", {"p": pid})
    if kind == "pending_rules":
        return _rows("SELECT id, rule_type, title, source_page, review_status, "
                     "raw_text FROM curriculum_rules "
                     "WHERE plan_id=:p AND review_status='pending' ORDER BY id",
                     {"p": pid})
    if kind == "scope_requirements":
        return _rows("SELECT id, requirement_type, raw_text, amount, scope, "
                     "review_status, module_id, source_page, review_reason "
                     "FROM module_requirements WHERE plan_id=:p "
                     "AND (review_status='pending' OR scope='unknown') "
                     "ORDER BY id", {"p": pid})
    if kind == "requirement_modules":
        return _requirement_rows(pid)
    if kind == "audit":
        a = _audit_plans([pid]).get(pid, {"entries": [], "suspects": []})
        return a["suspects"]
    raise HTTPException(404, "未知 kind: " + kind)


@app.get("/api/plans/{pid}/table")
def table_context(pid: int, table_id: str, focus_id: int = None):
    rows = _rows(
        "SELECT pc.id, pc.course_code, pc.course_name, pc.credits, pc.course_category, "
        "pc.review_status, pc.module_id, m.name AS module_name, m.path AS module_path, "
        "pc.row_id, pc.semester_raw, pc.source_page "
        "FROM plan_courses pc LEFT JOIN curriculum_modules m ON m.id=pc.module_id "
        "WHERE pc.plan_id=:p AND pc.table_id=:t ORDER BY pc.id",
        {"p": pid, "t": table_id})
    for r in rows:
        r["module_path"] = " / ".join(_path_list(r["module_path"]))
        r["focus"] = (focus_id is not None and r["id"] == focus_id)
    return rows


# ---------- 「十一」canonical 目标树（前后端共用的层级口径）----------

_ELEVEN_PATH = Path(__file__).parent / "_eleven_parse.json"
_CANON: dict = {}
#: 缓存有效期：重新入库会重建 curriculum_plans（新 plan id），缓存过期才能跟上。
_CANON_TTL = 60.0


def _canon_fresh() -> bool:
    return (time.time() - _CANON.get("ts", 0)) < _CANON_TTL


def _canonical_paths() -> dict:
    """{源文件名: [路径 tuple]}；缺文件时返回空，审核台退化为只显示现状。"""
    if not _canon_fresh():
        mapping = {}
        try:
            for item in json.loads(_ELEVEN_PATH.read_text(encoding="utf-8")):
                if item.get("error"):
                    continue
                mapping[item["file"]] = [tuple(p["path"])
                                         for p in item.get("paths") or []]
        except Exception:
            mapping = {}
        _CANON["map"] = mapping
    return _CANON.get("map") or {}


def _plan_source_files() -> dict:
    """plan_id → 源 PDF 文件名（与十一解析产物对齐用）。"""
    if not _canon_fresh() or "files" not in _CANON:
        try:
            rows = _rows(
                "SELECT p.id, d.source_metadata->'extracted'->>'source_filename' AS fn "
                "FROM curriculum_plans p "
                "JOIN documents d ON d.id::text = p.document_id::text")
            _CANON["files"] = {r["id"]: r["fn"] for r in rows}
            _CANON["ts"] = time.time()
        except Exception:
            _CANON["files"] = {}
    return _CANON["files"]


@app.get("/api/plans/{pid}/tree_audit")
def tree_audit(pid: int):
    """模块树的层级体检：现存结构 vs「十一」canonical 应有结构。

    前端据此标注每个模块「应为几级」「应挂在哪」，以及根模块数是否等于应有值。
    只读，不改任何数据。
    """
    targets = _canonical_paths().get(_plan_source_files().get(pid) or "", [])
    rows = _rows("SELECT id, name, path, parent_id FROM curriculum_modules "
                 "WHERE plan_id=:p ORDER BY id", {"p": pid})
    by_id = {r["id"]: r for r in rows}
    roots_actual = [r for r in rows
                    if not r["parent_id"] or r["parent_id"] not in by_id]
    if not targets:
        return {"available": False, "roots_expected": None,
                "roots_actual": len(roots_actual), "items": {},
                "reason": "未找到该方案的「十一」解析结果"}

    import _tree_match as tm
    index = tm.build_index(targets)

    def depth_of(mod):
        seen, cur, depth = set(), mod, 0
        while cur.get("parent_id") in by_id and cur["parent_id"] not in seen:
            seen.add(cur["parent_id"])
            cur = by_id[cur["parent_id"]]
            depth += 1
            if depth > 20:
                break
        return depth

    items, misplaced, unmatched = {}, [], []
    for r in rows:
        target, how, rename = tm.match_path(_path_list(r["path"]), r["name"], index)
        actual = depth_of(r)
        exp = len(target) - 1 if target else None
        items[str(r["id"])] = {
            "exp_depth": exp,
            "actual_depth": actual,
            "canonical_path": " / ".join(target) if target else None,
            "exp_parent": (" / ".join(target[:-1])
                           if target and len(target) > 1 else None),
            "matched_by": how,
            "rename_to": rename,
        }
        if target is None:
            unmatched.append(r["id"])
        elif exp != actual:
            misplaced.append(r["id"])
    return {
        "available": True,
        "roots_expected": len({p[0] for p in targets}),
        "roots_actual": len(roots_actual),
        "targets": len(targets),
        "modules": len(rows),
        "misplaced": len(misplaced),
        "unmatched": len(unmatched),
        "items": items,
    }


# ---------- PDF 页渲染（可高亮课程代码） ----------

@app.get("/api/pdf_page")
def pdf_page(plan_id: int, page: int, hl: str = "", crop: int = 0):
    plan = _rows("SELECT major_name FROM curriculum_plans WHERE id=:i",
                 {"i": plan_id})
    if not plan:
        raise HTTPException(404, "plan 不存在")
    f = PLAN_FILES.get(plan[0]["major_name"])
    if f is None:
        raise HTTPException(404, "未找到该专业对应 PDF 文件")
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    terms = [t.strip() for t in (hl or "").split("|") if t.strip()][:4]
    tag = ("_hl" + str(abs(hash("|".join(terms)))) if terms else "") + ("_c4" if crop else "")
    cache = CACHE_DIR / ("p%d_%d%s.png" % (plan_id, page, tag))
    if not cache.exists():
        import fitz
        doc = fitz.open(f)
        try:
            if page < 1 or page > doc.page_count:
                raise HTTPException(404, "页码越界：共 %d 页" % doc.page_count)
            pg = doc[page - 1]
            hits = []
            for t in terms:
                for rect in pg.search_for(t):
                    pg.draw_rect(rect, color=(0.86, 0.15, 0.15), width=1.6)
                    hits.append(rect)
            if crop and hits:
                r = hits[0]
                # 以命中行所在表格为裁剪范围：横向取贯穿该行的表格竖线（含模块/课程类别列），
                # 纵向取整张表（露出各级模块分组名与课程行），避免只裁到课程名一列。
                xs, ys, bounds = [], [], []
                for dr in pg.get_drawings():
                    for it in dr["items"]:
                        if it[0] == "l":
                            p1, p2 = it[1], it[2]
                            if abs(p1.x - p2.x) < 1 and abs(p1.y - p2.y) >= 8:
                                if min(p1.y, p2.y) <= r.y1 + 2 and max(p1.y, p2.y) >= r.y0 - 2:
                                    xs += [p1.x, p2.x]
                            elif abs(p1.y - p2.y) < 1 and abs(p1.x - p2.x) >= 40:
                                if min(p1.x, p2.x) <= r.x0 <= max(p1.x, p2.x):
                                    ys.append(p1.y)
                                    bounds.append((p1.y, min(p1.x, p2.x)))
                        elif it[0] == "re":
                            rr = it[1]
                            if rr.width < 1.5 and rr.height >= 8:
                                if rr.y0 <= r.y1 + 2 and rr.y1 >= r.y0 - 2:
                                    xs += [rr.x0, rr.x1]
                            elif rr.height < 1.5 and rr.width >= 40:
                                if rr.x0 <= r.x0 <= rr.x1:
                                    ys.append(rr.y0)
                                    bounds.append((rr.y0, rr.x0))
                if xs and min(xs) < r.x0 and max(xs) > r.x1:
                    x0, x1 = min(xs) - 8, max(xs) + 8
                else:
                    x0, x1 = r.x0 - 70, r.x0 + 470
                table_left = min(xs) if xs else r.x0 - 70
                if ys:
                    # 高亮行所在的“模块分组块”：分组边界线会从左起第二列（模块子列）开始画
                    gb = sorted({y for (y, lx) in bounds if lx <= table_left + 22})
                    top = max([y for y in gb if y <= r.y0 - 2] or [min(ys)])
                    bot = min([y for y in gb if y >= r.y1 + 2] or [max(ys)])
                    if top - min(ys) < 60:  # 第一组：连同表头一起裁，避免把表头文字切一半
                        top = min(ys)
                    if bot - top < 470:  # 太薄的组补足上下文，避免图太小
                        if top - min(ys) >= max(ys) - bot:
                            top = max(min(ys), bot - 470)
                        else:
                            bot = min(max(ys), top + 470)
                    y0, y1 = top - 6, bot + 6
                else:
                    y0, y1 = r.y0 - 240, r.y1 + 240
                clip = fitz.Rect(max(pg.rect.x0 + 4, x0), max(pg.rect.y0 + 4, y0),
                                 min(pg.rect.x1 - 4, x1), min(pg.rect.y1 - 4, y1))
                pix = pg.get_pixmap(matrix=fitz.Matrix(2.0, 2.0), clip=clip)
            else:
                pix = pg.get_pixmap(matrix=fitz.Matrix(2.0, 2.0))
            pix.save(cache)
        finally:
            doc.close()
    return FileResponse(cache, media_type="image/png")


# ---------- 裁定（全部单事务 + rowcount 校验 + dry_run + 日志） ----------

class _DryRun(Exception):
    pass


def _txn(dry_run):
    """用法：for c in _txn(...): ... ；循环体内 raise 使事务回滚。"""
    class _Ctx:
        def __iter__(self):
            try:
                with engine.begin() as c:
                    yield c
                    if dry_run:
                        raise _DryRun()
            except _DryRun:
                pass
    return iter(_Ctx())


def _resolve_module(c, plan_id, module_id, module_name):
    if module_id is not None:
        row = c.execute(text("SELECT name FROM curriculum_modules "
                            "WHERE id=:i AND plan_id=:p"),
                        {"i": module_id, "p": plan_id}).fetchone()
        if row is None:
            raise HTTPException(400, "module_id 不属于该方案")
        return module_id, row.name
    if module_name:
        rows = c.execute(text("SELECT id FROM curriculum_modules "
                              "WHERE plan_id=:p AND name=:n"),
                          {"p": plan_id, "n": module_name}).fetchall()
        if len(rows) != 1:
            raise HTTPException(400, "模块名「%s」在该方案内命中 %d 个，请从下拉选择"
                                % (module_name, len(rows)))
        return rows[0].id, module_name
    raise HTTPException(400, "module_id / module_name 至少给一个")


def _course_before(c, plan_id, codes):
    names, params = _numbered(list(codes), "c")
    params["p"] = plan_id
    rows = c.execute(text(
        "SELECT id, course_code, course_name, table_id, course_category, module_id, "
        "review_status, verification_source, review_reason, source_page FROM plan_courses "
        "WHERE plan_id=:p AND course_code IN " + _ph(names) + " ORDER BY id"),
        params).fetchall()
    return [dict(r._mapping) for r in rows]


def _module_descendants(c, plan_id, module_path, exclude_id):
    """返回该路径下的全部子孙模块（含原 path/parent_id），按 path 深度升序。"""
    rows = c.execute(text(
        "SELECT id, name, path, parent_id FROM curriculum_modules "
        "WHERE plan_id=:p AND id<>:i AND path::text LIKE :pfx ORDER BY id"),
        {"p": plan_id, "i": exclude_id,
         "pfx": json.dumps(_path_list(module_path), ensure_ascii=False)[:-1] + "%"}).fetchall()
    base = list(module_path)
    out = []
    for r in rows:
        cp = _path_list(r.path)
        if cp[:len(base)] == base:
            out.append(dict(r._mapping))
    out.sort(key=lambda x: len(_path_list(x["path"])))
    return out


def _move_module(c, plan_id, module_id, new_parent_id):
    """把模块挂到新父（None=提升为根），同步重写整棵子树的 path。"""
    row = c.execute(text("SELECT id, name, path, parent_id, source_page "
                         "FROM curriculum_modules WHERE plan_id=:p AND id=:i"),
                    {"p": plan_id, "i": module_id}).fetchone()
    if row is None:
        raise HTTPException(400, "模块不存在（id=%s）" % module_id)
    mod = dict(row._mapping)
    old_path = _path_list(mod["path"])
    parent = None
    if new_parent_id is not None:
        prow = c.execute(text("SELECT id, name, path FROM curriculum_modules "
                              "WHERE plan_id=:p AND id=:i"),
                         {"p": plan_id, "i": new_parent_id}).fetchone()
        if prow is None:
            raise HTTPException(400, "新父模块不存在（id=%s）" % new_parent_id)
        parent = dict(prow._mapping)
        if _path_list(parent["path"])[:len(old_path)] == old_path:
            raise HTTPException(400, "不能把模块挂到它自己或自己的子孙下")
    new_path = (_path_list(parent["path"]) if parent else []) + [mod["name"]]
    if new_path == old_path:
        raise HTTPException(400, "层级没有变化（已经是该父的子模块）")
    dup = c.execute(text("SELECT id FROM curriculum_modules WHERE plan_id=:p "
                         "AND path=CAST(:pt AS jsonb) AND id<>:i"),
                    {"p": plan_id, "pt": json.dumps(new_path, ensure_ascii=False),
                     "i": module_id}).fetchall()
    if dup:
        raise HTTPException(400, "目标位置已存在同名模块（id=%s），请先改名或合并" % dup[0].id)
    desc = _module_descendants(c, plan_id, old_path, module_id)
    c.execute(text("UPDATE curriculum_modules SET parent_id=:par, path=CAST(:pt AS jsonb) "
                   "WHERE id=:i"),
              {"par": new_parent_id, "pt": json.dumps(new_path, ensure_ascii=False),
               "i": module_id})
    for ch in desc:
        cp = _path_list(ch["path"])
        c.execute(text("UPDATE curriculum_modules SET path=CAST(:pt AS jsonb) WHERE id=:i"),
                  {"pt": json.dumps(new_path + cp[len(old_path):], ensure_ascii=False),
                   "i": ch["id"]})
    before = {"module": mod, "children": desc}
    after = {"module_id": module_id, "parent_id": new_parent_id,
             "path": new_path, "moved_children": len(desc)}
    result = {"module_id": module_id, "name": mod["name"],
              "old_path": " / ".join(old_path), "path": " / ".join(new_path),
              "parent_id": new_parent_id, "moved_children": len(desc)}
    return before, after, result


def _restore_module_positions(c, before):
    """按 before{module, children} 还原模块 path + parent_id（撤销 module_move / 批量挂父）。"""
    n = 0
    for m in ([before.get("module") or {}] + list(before.get("children") or [])):
        if not m.get("id"):
            continue
        c.execute(text("UPDATE curriculum_modules SET path=CAST(:pt AS jsonb), "
                       "parent_id=:par WHERE id=:i"),
                  {"pt": json.dumps(_path_list(m.get("path")), ensure_ascii=False),
                   "par": m.get("parent_id"), "i": m.get("id")})
        n += 1
    return n


class CourseDecision(BaseModel):
    plan_id: int
    course_codes: list = []
    row_ids: list = []
    module_id: int = None
    module_name: str = None
    rationale: str
    dry_run: bool = False
    allow_override: bool = False
    confirm_mixed: bool = False


class RuleDecision(BaseModel):
    plan_id: int = None
    rule_type: str
    rationale: str
    dry_run: bool = False


class ScopeDecision(BaseModel):
    requirement_ids: list
    scope: str
    rationale: str
    dry_run: bool = False


class ReqModuleDecision(BaseModel):
    """表内说明行 → 所属模块（按表内分组/文本证据归位）。"""
    plan_id: int
    requirement_ids: list
    module_id: int
    scope: str = "module"
    rationale: str
    dry_run: bool = False


class MergeDecision(BaseModel):
    plan_id: int
    source_module_id: int
    target_module_id: int
    rationale: str
    dry_run: bool = False


class RenameDecision(BaseModel):
    plan_id: int
    module_id: int
    name: str
    rationale: str
    dry_run: bool = False


class ResetDecision(BaseModel):
    plan_id: int = None
    course_codes: list = []
    module_id: int = None
    only_human: bool = True
    all_plans: bool = False
    rationale: str = "重置为待审"
    dry_run: bool = False


class ModuleMove(BaseModel):
    plan_id: int
    module_id: int
    new_parent_id: Optional[int] = None
    rationale: str
    dry_run: bool = False


class ModuleMoveBatch(BaseModel):
    plan_id: int
    items: list = []
    rationale: str
    dry_run: bool = False
    confirm_large: bool = False


@app.post("/api/decide/course")
def decide_course(d: CourseDecision):
    if not d.rationale.strip():
        raise HTTPException(400, "必须填写裁定依据（rationale）")
    codes = [c for c in dict.fromkeys(d.course_codes) if c]
    ids = [int(i) for i in dict.fromkeys(d.row_ids)]
    if not codes and not ids:
        raise HTTPException(400, "未选择课程")
    _ensure_actions()
    with engine.connect() as c:
        mid, mname = _resolve_module(c, d.plan_id, d.module_id, d.module_name)
        before = _course_before(c, d.plan_id, codes) if codes else []
        if ids:
            names, params = _numbered(ids, "i")
            params["p"] = d.plan_id
            extra = [dict(r._mapping) for r in c.execute(text(
                "SELECT id, course_code, course_name, table_id, course_category, module_id, "
                "review_status, verification_source, review_reason, source_page "
                "FROM plan_courses WHERE plan_id=:p AND id IN " + _ph(names)), params).fetchall()]
            have = {r["id"] for r in before}
            before += [r for r in extra if r["id"] not in have]
    # 目标行：给了行号就精确到行；否则按课程码取行，同码多行时只动 pending 行
    targets, blocked = [], []
    if ids:
        by_id = {r["id"]: r for r in before}
        gone = [i for i in ids if i not in by_id]
        if gone:
            raise HTTPException(400, "以下行不属于该方案："
                                + "、".join(str(i) for i in gone))
        for i in ids:
            r = by_id[i]
            if r["review_status"] == "pending" or d.allow_override:
                targets.append(r)
            else:
                blocked.append(r)
    else:
        by_code = {}
        for r in before:
            by_code.setdefault(r["course_code"], []).append(r)
        missing = [x for x in codes if x not in by_code]
        if missing:
            raise HTTPException(400, "以下课程码在该方案不存在：" + "、".join(missing))
        for code in codes:
            rs = by_code[code]
            pend = [r for r in rs if r["review_status"] == "pending"]
            if pend:
                targets.extend(pend)
            elif d.allow_override:
                targets.extend(rs)
            else:
                blocked.extend(rs)
    if blocked:
        same = {}
        for r in before:
            same[r["course_code"]] = same.get(r["course_code"], 0) + 1
        return {"blocked": True, "kind": "not_pending",
                "courses": [{"id": r["id"], "code": r["course_code"],
                             "status": r["review_status"],
                             "module_id": r["module_id"],
                             "source": r["verification_source"],
                             "page": r["source_page"],
                             "same_code_rows": same.get(r["course_code"], 1)}
                            for r in blocked],
                "detail": "以下课程已不是 pending（同码多行的方案里只有 pending 那行可直接确认；"
                          "要覆盖已裁定的行请勾选「允许改判」）："
                          + "、".join("%s[第%s页 %s]" % (r["course_code"],
                                                        r["source_page"] or "?", r["review_status"])
                                     for r in blocked)}
    tables = sorted({r["table_id"] or "" for r in targets})
    categories = sorted({r["course_category"] or "" for r in targets})
    if not d.confirm_mixed and (len(tables) > 1 or len(categories) > 1):
        return {"blocked": True, "kind": "mixed",
                "tables": [t[:8] for t in tables],
                "categories": categories,
                "detail": "本批 %d 行课跨 %d 张表、%d 个课程类别（%s / %s）："
                          "批量把同一模块套给跨表跨类别的课极易出错，请二次确认，"
                          "或改为逐行裁定。"
                          % (len(targets), len(tables), len(categories),
                             "、".join(t[:8] for t in tables),
                             "、".join(categories))}
    target_ids = [r["id"] for r in targets]
    for c in _txn(d.dry_run):
        names, params = _numbered(target_ids, "i")
        params.update({"m": mid, "ra": d.rationale, "p": d.plan_id})
        sql = ("UPDATE plan_courses SET module_id=:m, review_status='verified', "
               "verification_source='human_review', "
               "review_reason=COALESCE(review_reason,'')||'；人工裁定：'||:ra "
               "WHERE plan_id=:p AND id IN " + _ph(names))
        if not d.allow_override:
            sql += " AND review_status='pending'"
        r = c.execute(text(sql), params)
        if r.rowcount != len(target_ids):
            raise HTTPException(400, "预期更新 %d 行，实际 %d 行，整单回滚"
                                % (len(target_ids), r.rowcount))
        action_id = _log(c, "course_override" if d.allow_override else "course_module",
                         d.plan_id,
                         "、".join(dict.fromkeys(x["course_code"] for x in targets)),
                         {"items": targets},
                         {"module_id": mid, "module_name": mname,
                          "suffix": "；人工裁定：" + d.rationale},
                         d.rationale)
        result = {"updated": r.rowcount, "module": mname, "module_id": mid,
                  "action_id": action_id}
    return dict(result, dry_run=d.dry_run)


@app.post("/api/decide/course_inferred")
def decide_course_inferred(d: CourseDecision):
    """批量"确认推断"：逐条解析 review_reason 中的推断模块（name/path/末级名）。"""
    if not d.rationale.strip():
        raise HTTPException(400, "必须填写裁定依据（rationale）")
    codes = [c for c in dict.fromkeys(d.course_codes) if c]
    if not codes:
        raise HTTPException(400, "未选择课程")
    _ensure_actions()
    mods = _rows("SELECT id, name, path FROM curriculum_modules WHERE plan_id=:p "
                 "ORDER BY id", {"p": d.plan_id})
    maps = _module_index(mods)
    results, ok_items = [], []
    for c in _txn(d.dry_run):
        for code in codes:
            row = c.execute(text("SELECT id, review_reason FROM plan_courses "
                                 "WHERE plan_id=:p AND course_code=:c "
                                 "AND review_status='pending'"),
                            {"p": d.plan_id, "c": code}).fetchone()
            if row is None:
                results.append({"code": code, "ok": False, "why": "非 pending 或不存在"})
                continue
            raw, ids, state = _resolve_inferred(maps, _raw_inferred(row.review_reason))
            if state != "ok":
                results.append({"code": code, "ok": False,
                                "why": ("推断「%s」命中 %d 个模块，需人工从下拉选择"
                                        % (raw, len(ids))) if state == "ambiguous"
                                       else "理由中无可解析的推断模块"})
                continue
            before = [dict(c.execute(text(
                "SELECT id, course_code, module_id, review_status, "
                "verification_source, review_reason FROM plan_courses WHERE id=:i"),
                {"i": row.id}).fetchone()._mapping)]
            c.execute(text(
                "UPDATE plan_courses SET module_id=:m, review_status='verified', "
                "verification_source='human_review', "
                "review_reason=COALESCE(review_reason,'')||'；人工确认推断：'||:ra "
                "WHERE id=:i AND review_status='pending'"),
                {"m": ids[0], "ra": d.rationale, "i": row.id})
            mname = next((m["name"] for m in mods if m["id"] == ids[0]), str(ids[0]))
            ok_items.append({"before": before, "module_id": ids[0],
                             "module_name": mname, "raw": raw})
            results.append({"code": code, "ok": True, "module": mname})
        if not ok_items:
            raise HTTPException(400, "没有任何一条可解析推断：" +
                                json.dumps(results, ensure_ascii=False))
        action_id = _log(c, "course_inferred", d.plan_id,
                         "、".join(x["before"][0]["course_code"] for x in ok_items),
                         {"items": [x["before"][0] for x in ok_items]},
                         {"module_id": ok_items[0]["module_id"],
                          "module_name": ok_items[0]["module_name"],
                          "suffix": "；人工确认推断：" + d.rationale},
                         d.rationale)
    return {"updated": len(ok_items), "detail": results, "action_id": action_id,
            "dry_run": d.dry_run}


@app.post("/api/decide/rule_verify")
def decide_rule_verify(d: RuleDecision):
    if not d.rationale.strip():
        raise HTTPException(400, "必须填写裁定依据（rationale）")
    _ensure_actions()
    for c in _txn(d.dry_run):
        where = " WHERE rule_type=:rt AND review_status='pending'"
        params = {"rt": d.rule_type}
        if d.plan_id is not None:
            where += " AND plan_id=:p"
            params["p"] = d.plan_id
        before_ids = [r.id for r in c.execute(
            text("SELECT id FROM curriculum_rules" + where), params).fetchall()]
        r = c.execute(text("UPDATE curriculum_rules SET review_status='verified'" + where),
                      params)
        action_id = _log(c, "rule_verify", d.plan_id,
                         "%s × %d" % (d.rule_type, r.rowcount),
                         {"ids": before_ids},
                         {"rule_type": d.rule_type, "updated": r.rowcount},
                         d.rationale)
        result = {"updated": r.rowcount, "action_id": action_id}
    return dict(result, dry_run=d.dry_run)


@app.post("/api/decide/requirement_scope")
def decide_requirement_scope(d: ScopeDecision):
    if not d.rationale.strip():
        raise HTTPException(400, "必须填写裁定依据（rationale）")
    if d.scope not in ("plan", "module", "table", "unknown"):
        raise HTTPException(400, "scope 取值非法")
    if not d.requirement_ids:
        raise HTTPException(400, "未选择要求行")
    _ensure_actions()
    for c in _txn(d.dry_run):
        names, params = _numbered(d.requirement_ids, "r")
        before = [dict(x._mapping) for x in c.execute(text(
            "SELECT id, scope, review_status, review_reason FROM module_requirements "
            "WHERE id IN " + _ph(names)), params).fetchall()]
        params.update({"s": d.scope, "ra": d.rationale})
        r = c.execute(text(
            "UPDATE module_requirements SET scope=:s, review_status='verified', "
            "review_reason=COALESCE(review_reason,'')||'；人工定界：'||:ra "
            "WHERE id IN " + _ph(names)), params)
        if r.rowcount != len(d.requirement_ids):
            raise HTTPException(400, "预期更新 %d 行，实际 %d 行，整单回滚"
                                % (len(d.requirement_ids), r.rowcount))
        action_id = _log(c, "requirement_scope", None,
                         "要求行 × %d" % r.rowcount,
                         {"items": before}, {"scope": d.scope}, d.rationale)
        result = {"updated": r.rowcount, "action_id": action_id}
    return dict(result, dry_run=d.dry_run)


@app.post("/api/decide/module_merge")
def decide_module_merge(d: MergeDecision):
    if not d.rationale.strip():
        raise HTTPException(400, "必须填写裁定依据（rationale）")
    if d.source_module_id == d.target_module_id:
        raise HTTPException(400, "源与目标相同")
    _ensure_actions()
    for c in _txn(d.dry_run):
        rows = c.execute(text("SELECT id, name, path, parent_id, sort_order, table_id, "
                              "row_start, row_end, source_page, inheritance, evidence, "
                              "review_status FROM curriculum_modules "
                              "WHERE plan_id=:p AND id IN (:s, :t)"),
                         {"p": d.plan_id, "s": d.source_module_id,
                          "t": d.target_module_id}).fetchall()
        by = {r.id: r for r in rows}
        if len(by) != 2:
            raise HTTPException(400, "模块 id 校验失败（须同属该方案且都存在）")
        src = dict(by[d.source_module_id]._mapping)
        sn, tn = src["name"], by[d.target_module_id].name
        course_ids = [x.id for x in c.execute(text(
            "SELECT id FROM plan_courses WHERE plan_id=:p AND module_id=:s"),
            {"p": d.plan_id, "s": d.source_module_id}).fetchall()]
        r1 = c.execute(text(
            "UPDATE plan_courses SET module_id=:t, "
            "review_reason=COALESCE(review_reason,'')||'；人工合并模块：'||:sn||'→'||:tn "
            "WHERE plan_id=:p AND module_id=:s"),
            {"t": d.target_module_id, "sn": sn, "tn": tn,
             "p": d.plan_id, "s": d.source_module_id})
        reqs = c.execute(text("SELECT id, plan_id, requirement_type, scope, value_state, "
                              "amount, raw_text, table_id, note_id, source_page, "
                              "review_status, review_reason FROM module_requirements "
                              "WHERE plan_id=:p AND module_id=:s"),
                         {"p": d.plan_id, "s": d.source_module_id}).fetchall()
        req_before, moved = [], 0
        deleted = 0
        for rq in reqs:
            rd = dict(rq._mapping)
            dup = c.execute(text("SELECT id FROM module_requirements "
                                 "WHERE plan_id=:p AND module_id=:t AND raw_text=:rt"),
                            {"p": d.plan_id, "t": d.target_module_id,
                             "rt": rd["raw_text"]}).fetchall()
            if dup:
                c.execute(text("DELETE FROM module_requirements WHERE id=:i"),
                          {"i": rd["id"]})
                deleted += 1
                req_before.append(dict(rd, action="deleted"))
            else:
                c.execute(text("UPDATE module_requirements SET module_id=:t "
                               "WHERE id=:i"),
                          {"t": d.target_module_id, "i": rd["id"]})
                moved += 1
                req_before.append(dict(rd, action="moved"))
        # 合并前先把源模块的子孙整体挂到目标下（否则父模块被删后会留悬空 parent_id）
        src_path = _path_list(src["path"])
        tgt_path = _path_list(by[d.target_module_id].path)
        desc = _module_descendants(c, d.plan_id, src_path, d.source_module_id)
        for ch in desc:
            cp = _path_list(ch["path"])
            newp = tgt_path + cp[len(src_path):]
            dup = c.execute(text("SELECT id FROM curriculum_modules WHERE plan_id=:p "
                                 "AND path=CAST(:pt AS jsonb) AND id<>:i"),
                            {"p": d.plan_id,
                             "pt": json.dumps(newp, ensure_ascii=False),
                             "i": ch["id"]}).fetchall()
            if dup:
                raise HTTPException(400, "合并后路径冲突：%s 已存在（id=%s），请先改名或合并"
                                    % (" / ".join(newp), dup[0].id))
            c.execute(text("UPDATE curriculum_modules SET path=CAST(:pt AS jsonb), "
                           "parent_id=:par WHERE id=:i"),
                      {"pt": json.dumps(newp, ensure_ascii=False),
                       "par": d.target_module_id if len(cp) == len(src_path) + 1
                       else ch["parent_id"],
                       "i": ch["id"]})
        c.execute(text("DELETE FROM curriculum_modules WHERE id=:s"),
                  {"s": d.source_module_id})
        action_id = _log(c, "module_merge", d.plan_id, "%s→%s" % (sn, tn),
                         {"source": src, "course_ids": course_ids,
                          "requirements": req_before, "children": desc,
                          "target_module_id": d.target_module_id},
                         {"target_module_id": d.target_module_id,
                          "moved_courses": r1.rowcount, "moved_requirements": moved,
                          "deleted_requirements": deleted,
                          "moved_children": len(desc)},
                         d.rationale)
        result = {"moved_courses": r1.rowcount, "moved_requirements": moved,
                  "deleted_duplicate_requirements": deleted,
                  "source": sn, "target": tn, "action_id": action_id}
    return dict(result, dry_run=d.dry_run)


class ModuleDelete(BaseModel):
    plan_id: int
    module_id: int
    rationale: str
    dry_run: bool = False


class ReassignDecision(BaseModel):
    """把某个碎片模块下的课程按「十一」canonical 归位到正确模块。

    与 decide/course 的区别：那是**人工裁定**（verification_source=human_review，
    且只动 pending 行）；这里是**程序按证据归位**（canonical_reconcile），
    允许动已 verified 的行，因为碎片模块本身就不在 canonical 树里。
    """
    plan_id: int
    source_module_id: int
    assignments: list = []      # [{"module_id": int, "course_ids": [int, ...]}]
    rationale: str
    dry_run: bool = False


@app.post("/api/decide/module_reassign")
def decide_module_reassign(d: ReassignDecision):
    if not d.rationale.strip():
        raise HTTPException(400, "必须填写裁定依据（rationale）")
    ids = [int(cid) for a in d.assignments for cid in (a.get("course_ids") or [])]
    if not ids:
        raise HTTPException(400, "没有要归位的课程")
    if len(ids) != len(set(ids)):
        raise HTTPException(400, "同一门课被分到多个目标模块")
    _ensure_actions()
    for c in _txn(d.dry_run):
        src = c.execute(text("SELECT id, name, path FROM curriculum_modules "
                             "WHERE plan_id=:p AND id=:i"),
                        {"p": d.plan_id, "i": d.source_module_id}).fetchone()
        if src is None:
            raise HTTPException(400, "源模块不存在或不属于该方案")
        names, params = _numbered(ids, "c")
        params.update({"p": d.plan_id, "s": d.source_module_id})
        before = [dict(r._mapping) for r in c.execute(text(
            "SELECT id, course_code, course_name, table_id, course_category, module_id, "
            "review_status, verification_source, review_reason, source_page "
            "FROM plan_courses WHERE plan_id=:p AND module_id=:s AND id IN "
            + _ph(names) + " ORDER BY id"), params).fetchall()]
        if len(before) != len(ids):
            raise HTTPException(400, "有 %d 门课程当前不在该碎片模块下，整单回滚"
                                % (len(ids) - len(before)))
        moved = 0
        for act in d.assignments:
            tids = [int(x) for x in act.get("course_ids") or []]
            if not tids:
                continue
            tgt = c.execute(text("SELECT id, name FROM curriculum_modules "
                                 "WHERE plan_id=:p AND id=:i"),
                            {"p": d.plan_id, "i": int(act["module_id"])}).fetchone()
            if tgt is None:
                raise HTTPException(400, "目标模块 %s 不属于该方案" % act["module_id"])
            nn, pp = _numbered(tids, "t")
            pp.update({"p": d.plan_id, "m": int(act["module_id"]),
                       "sn": src.name, "tn": tgt.name})
            r = c.execute(text(
                "UPDATE plan_courses SET module_id=:m, review_status='verified', "
                "verification_source='canonical_reconcile', "
                "review_reason=COALESCE(review_reason,'')||'；按十一对账归位：'||:sn||'→'||:tn "
                "WHERE plan_id=:p AND id IN " + _ph(nn)), pp)
            moved += r.rowcount
        action_id = _log(c, "module_reassign", d.plan_id,
                         "碎片归位 %s × %d" % (src.name, moved),
                         {"items": before}, {"assignments": d.assignments,
                                             "source_module_id": d.source_module_id},
                         d.rationale)
        result = {"moved": moved, "source": src.name, "action_id": action_id}
    return dict(result, dry_run=d.dry_run)


@app.post("/api/decide/requirement_module")
def decide_requirement_module(d: ReqModuleDecision):
    """把表内说明行挂到它所属的模块（按表内分组 / 文本证据归位，非人工裁定）。"""
    if not d.rationale.strip():
        raise HTTPException(400, "必须填写裁定依据（rationale）")
    if not d.requirement_ids:
        raise HTTPException(400, "未选择要求行")
    _ensure_actions()
    for c in _txn(d.dry_run):
        tgt = c.execute(text("SELECT id, name, path FROM curriculum_modules "
                             "WHERE plan_id=:p AND id=:i"),
                        {"p": d.plan_id, "i": d.module_id}).fetchone()
        if tgt is None:
            raise HTTPException(400, "目标模块不存在或不属于该方案")
        names, params = _numbered(d.requirement_ids, "r")
        params["p"] = d.plan_id
        before = [dict(x._mapping) for x in c.execute(text(
            "SELECT id, module_id, scope, review_status, review_reason "
            "FROM module_requirements WHERE plan_id=:p AND id IN " + _ph(names)),
            params).fetchall()]
        if len(before) != len(d.requirement_ids):
            raise HTTPException(400, "有要求行不属于该方案，整单回滚")
        params.update({"m": d.module_id, "s": d.scope,
                       "ra": d.rationale, "tn": tgt.name})
        r = c.execute(text(
            "UPDATE module_requirements SET module_id=:m, scope=:s, "
            "review_status='verified', "
            "review_reason=COALESCE(review_reason,'')||'；表内说明归位：'||:tn||'（'||:ra||'）' "
            "WHERE plan_id=:p AND id IN " + _ph(names)), params)
        action_id = _log(c, "requirement_module", d.plan_id,
                         "说明归位 %s × %d" % (tgt.name, r.rowcount),
                         {"items": before},
                         {"module_id": d.module_id, "scope": d.scope,
                          "requirement_ids": list(d.requirement_ids)},
                         d.rationale)
        result = {"updated": r.rowcount, "module": tgt.name, "action_id": action_id}
    return dict(result, dry_run=d.dry_run)


class ModuleCreate(BaseModel):
    plan_id: int
    name: str
    parent_id: Optional[int] = None
    source_page: Optional[int] = None
    rationale: str
    dry_run: bool = False
    move_course_codes: list = []


@app.post("/api/decide/module_delete")
def decide_module_delete(d: ModuleDelete):
    """删除纯碎片模块（0 课程、0 子模块）；有内容的模块必须先合并/搬走，避免把课程带走。"""
    if not d.rationale.strip():
        raise HTTPException(400, "必须填写裁定依据（rationale）")
    _ensure_actions()
    for c in _txn(d.dry_run):
        row = c.execute(text(
            "SELECT id, plan_id, parent_id, name, path, sort_order, table_id, row_start, "
            "row_end, source_page, inheritance, evidence, review_status "
            "FROM curriculum_modules WHERE plan_id=:p AND id=:i"),
            {"p": d.plan_id, "i": d.module_id}).fetchone()
        if row is None:
            raise HTTPException(400, "模块不存在或不属于该方案")
        mod = dict(row._mapping)
        nc = c.execute(text("SELECT count(*) FROM plan_courses WHERE plan_id=:p AND module_id=:i"),
                       {"p": d.plan_id, "i": d.module_id}).scalar()
        nk = c.execute(text("SELECT count(*) FROM curriculum_modules WHERE plan_id=:p AND parent_id=:i"),
                       {"p": d.plan_id, "i": d.module_id}).scalar()
        if nc or nk:
            raise HTTPException(400, "该模块还有 %d 门课程、%d 个子模块，不能直接删除："
                                "请用「合并」把课程并入目标模块（合并会保留课程），"
                                "或先调整子模块层级。" % (nc, nk))
        c.execute(text("DELETE FROM curriculum_modules WHERE id=:i"), {"i": d.module_id})
        # ★ path 是 jsonb 列，psycopg 取出来是 list —— 直接和字符串相加会
        #   TypeError 变成 HTTP 500（删除根模块曾经必现）。统一走 _path_list。
        path_text = " / ".join(_path_list(mod["path"]))
        action_id = _log(c, "module_delete", d.plan_id, "删除 " + path_text,
                         {"module": mod}, {"deleted_module_id": d.module_id}, d.rationale)
        result = {"deleted": d.module_id, "name": mod["name"], "path": path_text,
                  "action_id": action_id}
    return dict(result, dry_run=d.dry_run)


@app.post("/api/decide/module_create")
def decide_module_create(d: ModuleCreate):
    """新建模块（用于补齐被竖排切碎而整体缺失的模块，可顺带把课程迁入）。"""
    if not d.rationale.strip():
        raise HTTPException(400, "必须填写裁定依据（rationale）")
    name = d.name.strip()
    if not name:
        raise HTTPException(400, "模块名为空")
    _ensure_actions()
    for c in _txn(d.dry_run):
        parent = None
        if d.parent_id is not None:
            row = c.execute(text("SELECT id, name, path, parent_id FROM curriculum_modules "
                                 "WHERE plan_id=:p AND id=:i"),
                            {"p": d.plan_id, "i": d.parent_id}).fetchone()
            if row is None:
                raise HTTPException(400, "父模块不存在")
            parent = dict(row._mapping)
        path = (_path_list(parent["path"]) if parent else []) + [name]
        dup = c.execute(text("SELECT id FROM curriculum_modules WHERE plan_id=:p "
                             "AND path=CAST(:pt AS jsonb)"),
                        {"p": d.plan_id,
                         "pt": json.dumps(path, ensure_ascii=False)}).fetchall()
        if dup:
            raise HTTPException(400, "该路径的模块已存在（id=%s）" % dup[0].id)
        evidence = {"group_path": path, "module_cell": name,
                    "fragment_continuation": "confirmed", "created_by": "human_review"}
        mid = c.execute(text(
            "INSERT INTO curriculum_modules (plan_id, parent_id, name, path, sort_order, "
            "source_page, inheritance, evidence, review_status) "
            "VALUES (:p, :par, :n, CAST(:pt AS jsonb), "
            "(SELECT COALESCE(MAX(sort_order),0)+1 FROM curriculum_modules WHERE plan_id=:p), "
            ":sp, 'cell', CAST(:ev AS jsonb), 'verified') RETURNING id"),
            {"p": d.plan_id, "par": d.parent_id, "n": name, "sp": d.source_page,
             "pt": json.dumps(path, ensure_ascii=False),
             "ev": json.dumps(evidence, ensure_ascii=False)}).scalar()
        codes = [x for x in dict.fromkeys(d.move_course_codes or []) if x]
        moved = 0
        before_items = []
        if codes:
            names, params = _numbered(codes, "c")
            params.update({"p": d.plan_id})
            before_items = [dict(x._mapping) for x in c.execute(text(
                "SELECT id, course_code, module_id, review_status, verification_source, "
                "review_reason FROM plan_courses WHERE plan_id=:p AND course_code IN "
                + _ph(names) + " ORDER BY id"), params).fetchall()]
            got = {b["course_code"] for b in before_items}
            missing = [x for x in codes if x not in got]
            if missing:
                raise HTTPException(400, "以下课程码在该方案不存在：" + "、".join(missing))
            r = c.execute(text(
                "UPDATE plan_courses SET module_id=:m, review_status='verified', "
                "verification_source='human_review', "
                "review_reason=COALESCE(review_reason,'')||'；人工新建模块：'||:ra "
                "WHERE plan_id=:p AND course_code IN " + _ph(names)),
                dict(params, m=mid, ra=d.rationale))
            moved = r.rowcount
        action_id = _log(c, "module_create", d.plan_id, "新建 %s" % " / ".join(path),
                         {"module_id": mid, "courses": before_items},
                         {"name": name, "path": path, "moved_courses": moved},
                         d.rationale)
        result = {"module_id": mid, "name": name, "path": " / ".join(path),
                  "moved_courses": moved, "action_id": action_id}
    return dict(result, dry_run=d.dry_run)


@app.post("/api/decide/module_rename")
def decide_module_rename(d: RenameDecision):
    if not d.rationale.strip():
        raise HTTPException(400, "必须填写裁定依据（rationale）")
    name = d.name.strip()
    if not name:
        raise HTTPException(400, "新模块名为空")
    _ensure_actions()
    for c in _txn(d.dry_run):
        row = c.execute(text("SELECT id, name, path, parent_id FROM curriculum_modules "
                             "WHERE plan_id=:p AND id=:i"),
                        {"p": d.plan_id, "i": d.module_id}).fetchone()
        if row is None:
            raise HTTPException(400, "模块不存在")
        old = dict(row._mapping)
        old_path = _path_list(old["path"])
        new_path = old_path[:-1] + [name] if old_path else [name]
        children = c.execute(text(
            "SELECT id, name, path FROM curriculum_modules "
            "WHERE plan_id=:p AND id<>:i AND path::text LIKE :pfx ORDER BY id"),
            {"p": d.plan_id, "i": d.module_id,
             "pfx": json.dumps(old_path, ensure_ascii=False)[:-1] + "%"}
        ).fetchall()
        child_before = [dict(x._mapping) for x in children]
        c.execute(text("UPDATE curriculum_modules SET name=:n, path=CAST(:pt AS jsonb) "
                       "WHERE id=:i"),
                  {"n": name, "pt": json.dumps(new_path, ensure_ascii=False),
                   "i": d.module_id})
        for ch in children:
            cp = _path_list(ch.path)
            if cp[:len(old_path)] == old_path:
                c.execute(text("UPDATE curriculum_modules SET path=CAST(:pt AS jsonb) "
                               "WHERE id=:i"),
                          {"pt": json.dumps(new_path + cp[len(old_path):],
                                            ensure_ascii=False), "i": ch.id})
        action_id = _log(c, "module_rename", d.plan_id, "%s→%s" % (old["name"], name),
                         {"module": old, "children": child_before},
                         {"module_id": d.module_id, "name": name, "path": new_path},
                         d.rationale)
        result = {"module_id": d.module_id, "old_name": old["name"], "name": name,
                  "path": " / ".join(new_path), "children": len(child_before),
                  "action_id": action_id}
    return dict(result, dry_run=d.dry_run)


@app.post("/api/decide/module_move")
def decide_module_move(d: ModuleMove):
    """把模块挂到新父下（new_parent_id 为空 = 提升为一级根），整棵子树 path 同步重写。"""
    if not d.rationale.strip():
        raise HTTPException(400, "必须填写裁定依据（rationale）")
    _ensure_actions()
    for c in _txn(d.dry_run):
        before, after, result = _move_module(c, d.plan_id, d.module_id, d.new_parent_id)
        action_id = _log(c, "module_move", d.plan_id,
                         "%s：%s → %s" % (result["name"], result["old_path"], result["path"]),
                         before, after, d.rationale)
    return dict(result, action_id=action_id, dry_run=d.dry_run)


@app.post("/api/decide/module_move_batch")
def decide_module_move_batch(d: ModuleMoveBatch):
    """批量挂父：一条日志、一键整批撤销；超过 10 条要求 confirm_large。"""
    if not d.rationale.strip():
        raise HTTPException(400, "必须填写裁定依据（rationale）")
    items = [x for x in (d.items or []) if x.get("module_id")]
    if not items:
        raise HTTPException(400, "没有要移动的模块")
    if len(items) > 10 and not d.confirm_large:
        raise HTTPException(400, "一次移动 %d 个模块超过 10 个，请传 confirm_large=true"
                            % len(items))
    _ensure_actions()
    for c in _txn(d.dry_run):
        ids = [int(x["module_id"]) for x in items]
        names, params = _numbered(ids, "m")
        params["p"] = d.plan_id
        depth = {r.id: len(_path_list(r.path)) for r in c.execute(text(
            "SELECT id, path FROM curriculum_modules WHERE plan_id=:p AND id IN "
            + _ph(names)), params).fetchall()}
        missing = [i for i in ids if i not in depth]
        if missing:
            raise HTTPException(400, "以下模块不属于该方案：" + "、".join(map(str, missing)))
        ordered = sorted(items, key=lambda x: depth[int(x["module_id"])])
        befores, afters = [], []
        for it in ordered:
            before, after, _res = _move_module(c, d.plan_id, int(it["module_id"]),
                                               it.get("new_parent_id"))
            befores.append(before)
            afters.append(after)
        action_id = _log(c, "module_move_batch", d.plan_id,
                         "批量挂父 %d 个模块" % len(items),
                         {"items": befores}, {"items": afters}, d.rationale)
    return {"moved": len(items), "action_id": action_id, "dry_run": d.dry_run,
            "items": afters}


def _strip_human(reason):
    reason = reason or ""
    idx = reason.find("；人工")
    return reason[:idx] if idx >= 0 else reason


@app.post("/api/reset/course")
def reset_course(d: ResetDecision):
    """把已裁定的行退回 pending（默认只退人工裁定的行），理由恢复原文前缀。"""
    if d.plan_id is None and not d.course_codes and not d.all_plans:
        raise HTTPException(400, "必须给 plan_id / course_codes / all_plans 之一")
    _ensure_actions()
    where = ["review_status='verified'"]
    params = {}
    if d.plan_id is not None:
        where.append("plan_id=:p")
        params["p"] = d.plan_id
    if d.course_codes:
        names, np_ = _numbered([x for x in dict.fromkeys(d.course_codes) if x], "c")
        where.append("course_code IN " + _ph(names))
        params.update(np_)
    if d.module_id is not None:
        where.append("module_id=:m")
        params["m"] = d.module_id
    if d.only_human:
        where.append("verification_source='human_review'")
    sql_where = " WHERE " + " AND ".join(where)
    for c in _txn(d.dry_run):
        before = [dict(x._mapping) for x in c.execute(text(
            "SELECT id, course_code, module_id, review_status, verification_source, "
            "review_reason FROM plan_courses" + sql_where), params).fetchall()]
        if not before:
            raise HTTPException(400, "没有匹配的已裁定行")
        for b in before:
            c.execute(text(
                "UPDATE plan_courses SET module_id=NULL, review_status='pending', "
                "verification_source='none', review_reason=:r WHERE id=:i"),
                {"r": _strip_human(b["review_reason"]) or None, "i": b["id"]})
        action_id = _log(c, "reset_pending", d.plan_id, "重置 %d 行" % len(before),
                         {"items": before}, {"module_id": None}, d.rationale)
        result = {"reset": len(before), "action_id": action_id,
                  "courses": [b["course_code"] for b in before][:50]}
    return dict(result, dry_run=d.dry_run)


# ---------- 日志与撤销 ----------

@app.get("/api/log")
def review_log(plan_id: int = None, limit: int = 100):
    _ensure_actions()
    sql = ("SELECT id, ts, op, plan_id, target, before, after, rationale, undone, "
           "undo_of FROM review_actions")
    params = {"lim": max(1, min(limit, 500))}
    if plan_id is not None:
        sql += " WHERE plan_id=:p"
        params["p"] = plan_id
    sql += " ORDER BY id DESC LIMIT :lim"
    rows = _rows(sql, params)
    for r in rows:
        r["ts"] = r["ts"].isoformat(timespec="seconds") if r["ts"] else None
        r["before"] = _jsonv(r["before"])
        r["after"] = _jsonv(r["after"])
    return rows


def _restore_courses(c, items):
    for it in items or []:
        c.execute(text(
            "UPDATE plan_courses SET module_id=:m, review_status=:s, "
            "verification_source=:v, review_reason=:r WHERE id=:i"),
            {"m": it.get("module_id"), "s": it.get("review_status"),
             "v": it.get("verification_source") or "none", "r": it.get("review_reason"),
             "i": it.get("id")})


@app.post("/api/undo/{action_id}")
def undo_action(action_id: int, dry_run: bool = False):
    _ensure_actions()
    row = _rows("SELECT * FROM review_actions WHERE id=:i", {"i": action_id})
    if not row:
        raise HTTPException(404, "日志不存在")
    act = row[0]
    if act["undone"]:
        raise HTTPException(400, "该操作已撤销过")
    if act["op"] == "undo":
        raise HTTPException(400, "撤销记录不能再次撤销")
    before = _jsonv(act["before"]) or {}
    detail = {}
    new_id = None
    try:
        with engine.begin() as c:
            if act["op"] in ("course_module", "course_override", "course_inferred",
                             "reset_pending", "module_reassign"):
                _restore_courses(c, before.get("items"))
                detail = {"restored_courses": len(before.get("items") or [])}
            elif act["op"] == "rule_verify":
                ids = before.get("ids") or []
                if ids:
                    names, params = _numbered(ids, "i")
                    c.execute(text("UPDATE curriculum_rules SET review_status='pending' "
                                   "WHERE id IN " + _ph(names)), params)
                detail = {"restored_rules": len(ids)}
            elif act["op"] == "requirement_scope":
                for it in before.get("items") or []:
                    c.execute(text("UPDATE module_requirements SET scope=:s, "
                                   "review_status=:rs, review_reason=:r WHERE id=:i"),
                              {"s": it.get("scope"), "rs": it.get("review_status"),
                               "r": it.get("review_reason"), "i": it.get("id")})
                detail = {"restored_requirements": len(before.get("items") or [])}
            elif act["op"] == "requirement_module":
                for it in before.get("items") or []:
                    c.execute(text("UPDATE module_requirements SET module_id=:m, "
                                   "scope=:s, review_status=:rs, review_reason=:r "
                                   "WHERE id=:i"),
                              {"m": it.get("module_id"), "s": it.get("scope"),
                               "rs": it.get("review_status"),
                               "r": it.get("review_reason"), "i": it.get("id")})
                detail = {"restored_requirements": len(before.get("items") or [])}
            elif act["op"] == "module_rename":
                mod = before.get("module") or {}
                c.execute(text("UPDATE curriculum_modules SET name=:n, path=CAST(:pt AS jsonb) "
                               "WHERE id=:i"),
                          {"n": mod.get("name"),
                           "pt": json.dumps(_path_list(mod.get("path")),
                                            ensure_ascii=False),
                           "i": mod.get("id")})
                for ch in before.get("children") or []:
                    c.execute(text("UPDATE curriculum_modules SET name=:n, "
                                   "path=CAST(:pt AS jsonb) WHERE id=:i"),
                              {"n": ch.get("name"),
                               "pt": json.dumps(_path_list(ch.get("path")),
                                                ensure_ascii=False),
                               "i": ch.get("id")})
                detail = {"restored_module": mod.get("name"),
                          "restored_children": len(before.get("children") or [])}
            elif act["op"] == "module_move":
                detail = {"restored_modules": _restore_module_positions(c, before)}
            elif act["op"] == "module_move_batch":
                n = 0
                for it in before.get("items") or []:
                    n += _restore_module_positions(c, it)
                detail = {"restored_modules": n, "restored_batches": len(before.get("items") or [])}
            elif act["op"] == "module_create":
                mid = before.get("module_id")
                _restore_courses(c, before.get("courses"))
                c.execute(text("DELETE FROM curriculum_modules WHERE id=:i"),
                          {"i": mid})
                detail = {"deleted_module_id": mid,
                          "restored_courses": len(before.get("courses") or [])}
            elif act["op"] == "module_merge":
                src = before.get("source") or {}
                new_id = c.execute(text(
                    "INSERT INTO curriculum_modules (plan_id, parent_id, name, path, "
                    "sort_order, table_id, row_start, row_end, source_page, inheritance, "
                    "evidence, review_status) VALUES (:pid, :par, :name, CAST(:pt AS jsonb), "
                    ":so, :tid, :rs, :re, :sp, :inh, CAST(:ev AS jsonb), :st) RETURNING id"),
                    {"pid": src.get("plan_id") or act["plan_id"],
                     "par": src.get("parent_id"),
                     "name": src.get("name"),
                     "pt": json.dumps(_path_list(src.get("path")), ensure_ascii=False),
                     "so": src.get("sort_order"), "tid": src.get("table_id"),
                     "rs": src.get("row_start"), "re": src.get("row_end"),
                     "sp": src.get("source_page"), "inh": src.get("inheritance"),
                     "ev": json.dumps(src.get("evidence"), ensure_ascii=False, default=str),
                     "st": src.get("review_status")}).scalar()
                ids = before.get("course_ids") or []
                if ids:
                    names, params = _numbered(ids, "i")
                    c.execute(text("UPDATE plan_courses SET module_id=:m WHERE id IN "
                                   + _ph(names)), dict(params, m=new_id))
                restored_req = 0
                for rq in before.get("requirements") or []:
                    if rq.get("action") == "moved":
                        c.execute(text("UPDATE module_requirements SET module_id=:m "
                                       "WHERE id=:i"), {"m": new_id, "i": rq.get("id")})
                    else:
                        c.execute(text(
                            "INSERT INTO module_requirements (plan_id, module_id, "
                            "requirement_type, scope, value_state, amount, raw_text, table_id, "
                            "note_id, source_page, review_status, review_reason) "
                            "VALUES (:p, :m, :rt, :sc, :vs, :am, :rw, :tid, :nid, :sp, :rs, :rr)"),
                            {"p": rq.get("plan_id"), "m": new_id,
                             "rt": rq.get("requirement_type"), "sc": rq.get("scope"),
                             "vs": rq.get("value_state"), "am": rq.get("amount"),
                             "rw": rq.get("raw_text"), "tid": rq.get("table_id"),
                             "nid": rq.get("note_id"), "sp": rq.get("source_page"),
                             "rs": rq.get("review_status"), "rr": rq.get("review_reason")})
                    restored_req += 1
                restored_ch = 0
                for ch in before.get("children") or []:
                    par = new_id if ch.get("parent_id") == src.get("id") else ch.get("parent_id")
                    c.execute(text("UPDATE curriculum_modules SET path=CAST(:pt AS jsonb), "
                                   "parent_id=:par WHERE id=:i"),
                              {"pt": json.dumps(_path_list(ch.get("path")),
                                                ensure_ascii=False),
                               "par": par, "i": ch.get("id")})
                    restored_ch += 1
                detail = {"recreated_module_id": new_id,
                          "restored_courses": len(ids),
                          "restored_requirements": restored_req,
                          "restored_children": restored_ch}
            elif act["op"] == "module_delete":
                mod = before.get("module") or {}
                new_id = c.execute(text(
                    "INSERT INTO curriculum_modules (plan_id, parent_id, name, path, "
                    "sort_order, table_id, row_start, row_end, source_page, inheritance, "
                    "evidence, review_status) VALUES (:pid, :par, :name, CAST(:pt AS jsonb), "
                    ":so, :tid, :rs, :re, :sp, :inh, CAST(:ev AS jsonb), :st) RETURNING id"),
                    {"pid": mod.get("plan_id") or act["plan_id"],
                     "par": mod.get("parent_id"), "name": mod.get("name"),
                     "pt": json.dumps(_path_list(mod.get("path")), ensure_ascii=False),
                     "so": mod.get("sort_order"), "tid": mod.get("table_id"),
                     "rs": mod.get("row_start"), "re": mod.get("row_end"),
                     "sp": mod.get("source_page"), "inh": mod.get("inheritance"),
                     "ev": json.dumps(mod.get("evidence"), ensure_ascii=False, default=str),
                     "st": mod.get("review_status")}).scalar()
                detail = {"recreated_module_id": new_id, "restored_name": mod.get("name")}
            else:
                raise HTTPException(400, "未知操作类型：" + str(act["op"]))
            c.execute(text("UPDATE review_actions SET undone=true WHERE id=:i"),
                      {"i": action_id})
            new_id = _log(c, "undo", act["plan_id"],
                          "撤销 #%d %s" % (action_id, act["op"]),
                          {"undo_of": action_id, "restored": detail}, None,
                          "撤销审核日志 #%d" % action_id)
            if dry_run:
                raise _DryRun()
    except _DryRun:
        pass
    return {"undone": action_id, "new_action_id": new_id, "op": act["op"],
            "detail": detail, "dry_run": dry_run}


# ---------- 入库草稿：程序只解析到这里，人工确认后才发布 ----------

_DRAFT_DDL = """
CREATE TABLE IF NOT EXISTS ingest_drafts (
  id serial primary key,
  filename text not null,
  title text not null,
  doc_type text not null,
  status text not null default 'draft',
  source_path text,
  pages int default 0,
  chunk_count int default 0,
  max_paragraph_chars int default 0,
  warnings jsonb,
  parse_issues jsonb,
  markdown text,
  chunks jsonb,
  curriculum jsonb,
  note text,
  reviewed_by text,
  reviewed_at timestamptz,
  published_document_id int,
  created_at timestamptz default now()
);
CREATE INDEX IF NOT EXISTS ingest_drafts_status_idx ON ingest_drafts(status, id DESC);
"""


def _ensure_drafts():
    with engine.begin() as c:
        for stmt in [s.strip() for s in _DRAFT_DDL.split(";") if s.strip()]:
            c.execute(text(stmt))


def _source_catalog():
    """可解析的源文件：培养方案 PDF（规章制度走前端上传，不再依赖本地 md 目录）。"""
    out = []
    for p in sorted(PLANS_DIR.glob("*.pdf")):
        out.append({"kind": "培养方案", "path": p.relative_to(ROOT).as_posix(),
                    "name": p.name, "size": p.stat().st_size})
    return out


def _chunk_brief(units):
    """块的轻量视图（列表用）；全文走单块接口。"""
    out = []
    for i, u in enumerate(units or []):
        text = u.get("text") or ""
        span = u.get("source_span") or [None, None]
        out.append({"i": i, "type": u.get("block_type") or u.get("entity_type") or "?",
                    "chars": len(text), "span": span,
                    "flags": u.get("review_flags") or [],
                    "head": text[:140].replace("\n", " ⏎ ")})
    return out


def _parse_source(rel_path: str, doc_type: str):
    """解析为 markdown + 切块，**不写任何正式表**（只返回结果）。"""
    from documents.catalog.document_chunks import build_chunks
    from documents.ingest import mdify

    path = (ROOT / rel_path).resolve()
    if ROOT.resolve() not in path.parents:
        raise HTTPException(400, "源文件必须位于项目目录内")
    if not path.is_file():
        raise HTTPException(404, "源文件不存在：" + rel_path)

    if path.suffix.lower() == ".pdf":
        from documents.ingest import plan_source
        markdown, stats = plan_source.convert_plan_pdf(path.read_bytes())
    else:
        markdown = path.read_text(encoding="utf-8")
        stats = {"source": "markdown"}

    # 版本号取正文 sha256（与发布时 document_versions 的口径一致），
    # 让草稿里的块本身就带得上、发布时不用再补。
    import hashlib
    version_id = hashlib.sha256(markdown.encode("utf-8")).hexdigest()
    units = build_chunks(markdown, doc_type, version_id=version_id)
    warnings = mdify.quality_reasons(markdown, pages=stats.get("pages"), stats=stats)
    warnings = list(warnings or [])
    if stats.get("layout_degraded"):
        warnings.append("文字页版面/表格解析不可用，已退回纯文本：表格结构未解析。")
    if stats.get("failed_pages"):
        warnings.append("解析失败页：" + "、".join(map(str, stats["failed_pages"])))
    if stats.get("empty_pages"):
        warnings.append("未识别出内容的页：" + "、".join(map(str, stats["empty_pages"])))
    if stats.get("scan_pages"):
        warnings.append("扫描页已 OCR（待核验）：" + "、".join(map(str, stats["scan_pages"])))
    flags = sorted({f for u in units for f in (u.get("review_flags") or [])})
    warnings.extend(flags)
    return {"markdown": markdown, "stats": stats, "units": units, "warnings": warnings}


@app.get("/api/index/status")
def index_status():
    """索引侧状态：词表是否就绪、向量块数、文档数、草稿数。"""
    vocab = ROOT / "model" / "bm25_vocab.json"
    _ensure_drafts()
    return {
        "bm25_ready": vocab.is_file(),
        "bm25_bytes": vocab.stat().st_size if vocab.is_file() else 0,
        "chunks": _rows("SELECT count(*) AS n FROM knowledge_chunks")[0]["n"],
        "documents": _rows("SELECT count(*) AS n FROM documents")[0]["n"],
        "drafts": _rows("SELECT count(*) AS n FROM ingest_drafts")[0]["n"],
    }


@app.post("/api/index/bm25")
def rebuild_bm25(request: Request):
    """重建 BM25 词表（语料级资产；发布前必须存在）。

    词表从当前向量集合的全量块统计（与生产入库的 _refresh_sparse 同路径）；
    这里由管理员显式触发，不在发布流程里静默重建。
    """
    from agent.tools.search_regulations.scripts.index_ops import indexing
    t0 = time.time()
    try:
        indexing._refresh_sparse()
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    from agent.tools.search_regulations.scripts.index_ops import bm25
    terms = len(bm25.load_vocab().get("terms") or {})
    return {"terms": terms, "seconds": round(time.time() - t0, 1),
            "by": request.state.user["username"]}


@app.get("/api/draft_sources")
def draft_sources():
    return _source_catalog()


class _ParseBody(BaseModel):
    path: str
    doc_type: Optional[str] = None


@app.post("/api/drafts/parse")
def parse_draft(body: _ParseBody, request: Request):
    """解析一份源文件并落草稿（status=draft）。程序到此为止，不入正式表。"""
    _ensure_drafts()
    rel = body.path.replace("\\", "/")
    doc_type = body.doc_type or ("培养方案" if rel.lower().endswith(".pdf") else "规章制度")
    result = _parse_source(rel, doc_type)
    title = Path(rel).stem
    with engine.begin() as c:
        row = c.execute(text("""
            INSERT INTO ingest_drafts (filename, title, doc_type, status, source_path,
                pages, chunk_count, max_paragraph_chars, warnings, parse_issues, markdown, chunks)
            VALUES (:f,:t,:dt,'draft',:sp,:pg,:cc,0,CAST(:w AS jsonb),CAST(:pi AS jsonb),:md,CAST(:ch AS jsonb))
            RETURNING id
        """), {
            "f": Path(rel).name, "t": title, "dt": doc_type, "sp": rel,
            "pg": int(result["stats"].get("pages") or result["stats"].get("pages_total") or 0),
            "cc": len(result["units"]),
            "w": json.dumps(result["warnings"], ensure_ascii=False),
            "pi": json.dumps(result["stats"], ensure_ascii=False, default=str),
            "md": result["markdown"],
            "ch": json.dumps(result["units"], ensure_ascii=False, default=str),
        }).first()
    return {"draft_id": row.id, "title": title, "doc_type": doc_type,
            "chunk_count": len(result["units"]), "warnings": result["warnings"],
            "by": request.state.user["username"]}


@app.get("/api/drafts")
def list_drafts(status: str = "", q: str = ""):
    _ensure_drafts()
    sql = ("SELECT id, filename, title, doc_type, status, pages, chunk_count, "
           "max_paragraph_chars, published_document_id, reviewed_by, reviewed_at, "
           "created_at, jsonb_array_length(COALESCE(warnings,'[]'::jsonb)) AS n_warn "
           "FROM ingest_drafts WHERE 1=1")
    params = {}
    if status:
        sql += " AND status=:s"
        params["s"] = status
    if q:
        sql += " AND (title ILIKE :q OR filename ILIKE :q)"
        params["q"] = "%" + q + "%"
    sql += " ORDER BY id DESC LIMIT 300"
    return _rows(sql, params)


def _draft(did: int):
    rows = _rows("SELECT * FROM ingest_drafts WHERE id=:i", {"i": did})
    if not rows:
        raise HTTPException(404, "草稿不存在")
    return rows[0]


def _chunks_of(row):
    v = row.get("chunks")
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except Exception:
            v = []
    return v or []


@app.get("/api/drafts/{did}")
def draft_detail(did: int):
    row = _draft(did)
    units = _chunks_of(row)
    types = {}
    for u in units:
        key = u.get("block_type") or u.get("entity_type") or "?"
        types[key] = types.get(key, 0) + 1
    chars = [len(u.get("text") or "") for u in units] or [0]
    return {"id": row["id"], "filename": row["filename"], "title": row["title"],
            "doc_type": row["doc_type"], "status": row["status"],
            "source_path": row["source_path"], "pages": row["pages"],
            "chunk_count": len(units), "max_paragraph_chars": row["max_paragraph_chars"],
            "warnings": _jsonv(row["warnings"]) or [],
            "parse_issues": _jsonv(row["parse_issues"]) or {},
            "published_document_id": row["published_document_id"],
            "reviewed_by": row["reviewed_by"],
            "reviewed_at": str(row["reviewed_at"]) if row["reviewed_at"] else None,
            "created_at": str(row["created_at"]) if row["created_at"] else None,
            "markdown_chars": len(row["markdown"] or ""),
            "markdown_head": (row["markdown"] or "")[:4000],
            "types": types, "chars_min": min(chars), "chars_max": max(chars),
            "chars_avg": round(sum(chars) / max(len(chars), 1)),
            "chunks": _chunk_brief(units)}


@app.get("/api/drafts/{did}/chunk/{idx}")
def draft_chunk(did: int, idx: int):
    row = _draft(did)
    units = _chunks_of(row)
    if idx < 0 or idx >= len(units):
        raise HTTPException(404, "块不存在")
    u = units[idx]
    return {"i": idx, "type": u.get("block_type") or u.get("entity_type"),
            "chars": len(u.get("text") or ""), "text": u.get("text") or "",
            "heading_path": u.get("heading_path") or [],
            "flags": u.get("review_flags") or [],
            "span": u.get("source_span")}


class _Rechunk(BaseModel):
    max_paragraph_chars: int = 0


@app.post("/api/drafts/{did}/rechunk")
def rechunk_draft(did: int, body: _Rechunk):
    """按人工给的段落块上限重新切块（只改草稿，不入库）。"""
    row = _draft(did)
    if row["status"] == "published":
        raise HTTPException(400, "已发布的草稿不能再改切块")
    from documents.catalog.document_chunks import build_chunks
    limit = max(0, int(body.max_paragraph_chars or 0))
    import hashlib
    version_id = hashlib.sha256((row["markdown"] or "").encode("utf-8")).hexdigest()
    units = build_chunks(row["markdown"] or "", row["doc_type"],
                         version_id=version_id, max_paragraph_chars=limit)
    with engine.begin() as c:
        c.execute(text("UPDATE ingest_drafts SET chunks=CAST(:ch AS jsonb), "
                       "chunk_count=:cc, max_paragraph_chars=:l WHERE id=:i"),
                  {"ch": json.dumps(units, ensure_ascii=False, default=str),
                   "cc": len(units), "l": limit, "i": did})
    chars = [len(u.get("text") or "") for u in units] or [0]
    return {"chunk_count": len(units), "max_paragraph_chars": limit,
            "chars_max": max(chars), "chars_avg": round(sum(chars) / max(len(chars), 1)),
            "chunks": _chunk_brief(units)}


class _Reject(BaseModel):
    note: str = ""


@app.post("/api/drafts/{did}/reject")
def reject_draft(did: int, body: _Reject, request: Request):
    _draft(did)
    with engine.begin() as c:
        c.execute(text("UPDATE ingest_drafts SET status='rejected', note=:n, "
                       "reviewed_by=:u, reviewed_at=now() WHERE id=:i"),
                  {"n": body.note, "u": request.state.user["username"], "i": did})
    return {"id": did, "status": "rejected"}


@app.delete("/api/drafts/{did}")
def delete_draft(did: int):
    _draft(did)
    with engine.begin() as c:
        c.execute(text("DELETE FROM ingest_drafts WHERE id=:i"), {"i": did})
    return {"deleted": did}


def _reset_availability(reason: str = "") -> str:
    """把维护窗口状态复位为 ready。

    入库失败会留下 `status=failed / updating_document=<id>` 的全局标记，之后
    **任何**发布都会被「请先处理上次中断的文档任务」挡住 —— 一次失败锁死全部。
    发布前后各复位一次，失败后也复位，避免把整个入库通道挂住。
    """
    from uuid import uuid4
    from documents.catalog.document_availability import _save, snapshot
    data = snapshot()
    if data.get("status") != "ready" or data.get("updating_document"):
        old = data.get("status")
        data.update(status="ready", revision=uuid4().hex, updating_document=None)
        _save(data)
        return "%s→ready（%s）" % (old, reason)
    return "ready"


@app.post("/api/drafts/{did}/publish")
def publish_draft(did: int, request: Request):
    """人工确认后发布：写 documents / knowledge_chunks / 表格结构 / 培养方案业务表。

    这是**唯一**的入库入口；解析永远不写正式表。
    """
    row = _draft(did)
    if row["status"] == "published":
        raise HTTPException(400, "该草稿已发布（document_id=%s）" % row["published_document_id"])
    title, markdown = row["title"], row["markdown"] or ""
    units = _chunks_of(row)
    if not markdown.strip():
        raise HTTPException(400, "正文为空，不能发布")
    if not units:
        raise HTTPException(400, "没有可入库的块，请先切块")

    import hashlib
    from agent.tools.search_regulations.scripts.index_ops import indexing
    from documents.catalog import document_repository
    from database.db import Document, SessionLocal

    source_path = ROOT / (row["source_path"] or "")
    asset_id = None
    if source_path.is_file() and source_path.suffix.lower() == ".pdf":
        asset_id = document_repository.save_asset(source_path.name, source_path.read_bytes(),
                                               parsed_markdown=markdown)
    source_type = "pdf" if source_path.suffix.lower() == ".pdf" else "md"
    parse_issues = _jsonv(row["parse_issues"]) or {}
    _reset_availability("发布前复位")
    try:
        indexing.prepare_add_document(
            title, markdown, source_type, row["doc_type"],
            source_filename=source_path.name or row["filename"],
            asset_id=asset_id, parse_issues=parse_issues, units=units)()
    except Exception as exc:
        _reset_availability("发布失败复位")
        raise HTTPException(500, "向量入库失败：%s" % exc)

    with SessionLocal() as db:
        doc = db.query(Document).filter(Document.title == title).first()
        if doc is None or doc.status != "ready":
            raise HTTPException(500, "入库后文档状态异常：%s" % (doc.status if doc else "missing"))
        document_id = doc.id
        db.commit()

    plan_id = None
    if row["doc_type"] == "培养方案":
        from documents.catalog.document_chunks import build_chunks
        from documents.curriculum import extract, publish_curriculum
        version_id = hashlib.sha256(markdown.encode("utf-8")).hexdigest()
        with SessionLocal() as db:
            units2 = build_chunks(markdown, row["doc_type"], document_id=document_id,
                                  version_id=version_id)
            payload = extract(markdown, units2, document_id=document_id, version_id=version_id,
                              title=title, category=row["doc_type"])
            publish_curriculum(db, payload)
            db.commit()
            from database.curriculum_models import CurriculumPlan
            plan = db.query(CurriculumPlan).filter_by(document_id=document_id,
                                                     version_id=version_id).first()
            plan_id = plan.id if plan else None

    with engine.begin() as c:
        c.execute(text("UPDATE ingest_drafts SET status='published', published_document_id=:d, "
                       "reviewed_by=:u, reviewed_at=now() WHERE id=:i"),
                  {"d": document_id, "u": request.state.user["username"], "i": did})
    return {"id": did, "status": "published", "document_id": document_id,
            "plan_id": plan_id, "chunk_count": len(units),
            "by": request.state.user["username"]}


if __name__ == "__main__":
    import uvicorn
    try:
        ensure_admin()
        _ensure_drafts()
    except Exception as exc:  # 数据库未起时不挡住启动，只在控制台打印
        print("启动自检失败（数据库可能未就绪）：", exc, flush=True)
    uvicorn.run(app, host="127.0.0.1", port=8081)
