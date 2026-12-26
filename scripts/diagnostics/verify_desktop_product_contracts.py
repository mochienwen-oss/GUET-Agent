"""Actual desktop ASGI file and conversation product contracts; synthetic data only."""
import io,json,sys,unittest,zipfile
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parent))
from verify_native_react_http import NativeHTTP,FixtureLease,calls
from database.db import Message,SessionLocal,ChatFile
from conversations import routes
from application import campus_artifacts

class DesktopContracts(NativeHTTP):
    def conversation(self,c,h,title="Fixture"):
        r=c.post("/api/conversations",headers=h,json={"title":title});self.assertEqual(r.status_code,200,r.text)
        return r.json()["id"]
    def ask(self,c,h,cid,text,**kw):
        return c.post("/api/chat",headers=h,json={"conversation_id":cid,"message":text,"outbound_consent":True,**kw})
    def test_exact_file_content_type_and_verified_bytes(self):
        from openpyxl import Workbook,load_workbook
        from docx import Document
        from artifacts.chat_files import _decode_csv
        c,_=self.setup_model(lambda body:{"role":"assistant","content":"Verified markdown answer."});h=self.login(c)
        a=self.conversation(c,h);b=self.conversation(c,h)
        base=f"/api/conversations/{a}"
        with patch.object(routes,"ConversationLease",FixtureLease):
            self.assertIn("Verified markdown answer.",self.ask(c,h,a,"Ask.").text)
        mid=c.get(base+"/messages").json()[-1]["id"]
        for ext,typ in (("md","text/markdown"),("docx","application/vnd.openxmlformats-officedocument.wordprocessingml.document")):
            r=c.get(base+f"/messages/{mid}/export/{ext}");self.assertEqual(r.status_code,200,r.text if ext=="md" else "bad DOCX")
            self.assertEqual(r.headers["content-type"].split(";")[0],typ)
            if ext=="md":self.assertEqual(r.content,b"Verified markdown answer.")
            else:self.assertIn("Verified markdown answer.",[p.text for p in Document(io.BytesIO(r.content)).paragraphs])
            self.assertEqual(c.get(f"/api/conversations/{b}/messages/{mid}/export/{ext}").status_code,404)
            created=c.post(base+"/documents",headers=h,json={"format":ext,"title":"Owned note","content":"Exact bytes."})
            self.assertEqual(created.status_code,200,created.text);file=created.json()["file"]["file_id"]
            download=c.get(base+f"/files/{file}/download");self.assertEqual(download.status_code,200)
            self.assertEqual(download.headers["content-type"].split(";")[0],typ)
            if ext=="md":self.assertEqual(download.content,b"Exact bytes.")
            else:self.assertIn("Exact bytes.",[p.text for p in Document(io.BytesIO(download.content)).paragraphs])
            self.assertEqual(c.get(f"/api/conversations/{b}/files/{file}/download").status_code,404)
        book=Workbook();book.active.append(["grade",80]);buf=io.BytesIO();book.save(buf);book.close()
        for name,data,typ in (("sample.xlsx",buf.getvalue(),"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
                              ("grades.csv","姓名,成绩\n学生,80".encode("gb18030"),"text/csv")):
            up=c.post(base+"/files",headers=h,files={"file":(name,data,typ)});self.assertEqual(up.status_code,200,up.text)
            file=up.json()["file"]["file_id"];download=c.get(base+f"/files/{file}/download")
            self.assertEqual(download.content,data);self.assertEqual(download.headers["content-type"].split(";")[0],typ)
            if name.endswith(".csv"):self.assertIn("charset=gb18030",download.headers["content-type"])
            else:load_workbook(io.BytesIO(download.content)).close()
        # Tampered fixture path now has the wrong size: never label those bytes
        # as a workbook or permit cross-conversation guessing.
        with SessionLocal() as db:
            row=db.get(ChatFile,file);Path(row.path).write_bytes(b"bad")
        self.assertEqual(c.get(base+f"/files/{file}/download").status_code,409)

    def test_history_cursor_byte_bound_and_complete_singleton(self):
        c,_=self.setup_model(lambda body:{"role":"assistant","content":"Fresh turn."});h=self.login(c)
        a=self.conversation(c,h);b=self.conversation(c,h);base=f"/api/conversations/{a}/messages"
        cards=[{"doc_id":"doc","version_id":"v","section_id":str(i),"title":"Example","heading_path":["Section"],
                "text":"章"*4000,"highlights":[{"start":j*160,"end":j*160+160,"text":"章"*160} for j in range(10)]}
               for i in range(32)]
        with SessionLocal() as db:
            ids=[]
            for i in range(55):
                q=Message(conversation_id=a,role="user",content=f"Question {i}");db.add(q);db.flush();ids.append(q.id)
                x=Message(conversation_id=a,role="assistant",content=f"Answer {i}")
                if i==30:
                    x.answer_json={"regulation_cards":cards,"regulations_status":"ok","text":x.content};x.files=[{"file_id":"a"*32,"filename":"Example.md","role":"result","size":6}]
                db.add(x);db.flush();ids.append(x.id)
            db.commit()
        # Insert a fresh real turn after the first cursor, then page backward;
        # older pages must remain a disjoint stable snapshot of the ID boundary.
        first=c.get(base+"?limit=50");self.assertEqual(first.status_code,200,first.text[:200])
        data=first.json();got=[r["id"] for r in data["messages"]];self.assertTrue(data["has_more"])
        self.assertEqual(got,ids[-len(got):]);self.assertEqual(data["next_before_id"],got[0])
        cursor=data["next_before_id"]
        with patch.object(routes,"ConversationLease",FixtureLease):
            self.assertIn("Fresh turn.",self.ask(c,h,a,"New turn after page.").text)
        saw_single=False
        while cursor is not None:
            r=c.get(base+f"?limit=50&before_id={cursor}");self.assertEqual(r.status_code,200,r.text[:200])
            page=r.json();rows=page["messages"];self.assertTrue(rows)
            page_ids=[m["id"] for m in rows]
            self.assertLess(page_ids[-1],cursor);self.assertEqual(page_ids,sorted(set(page_ids)))
            if len(r.content)>450000:
                saw_single=True;self.assertEqual(len(rows),1);self.assertLessEqual(len(r.content),768*1024)
                self.assertEqual(rows[0]["regulation_cards"],cards)
                self.assertEqual(rows[0]["files"][0]["filename"],"Example.md")
                self.assertNotIn("answer",rows[0])
            got=page_ids+got;cursor=page["next_before_id"]
            self.assertEqual(page["has_more"],cursor is not None)
        self.assertTrue(saw_single);self.assertEqual(got,ids)
        self.assertEqual(c.get(f"/api/conversations/{b}/messages?limit=50").json()["messages"],[])
        for suffix in ("?limit=0","?limit=101","?before_id=0","?limit=2&limit=3","?unknown=1"):
            self.assertGreaterEqual(c.get(base+suffix).status_code,400)
        self.assertIsInstance(c.get(base).json(),list)
        with SessionLocal() as db:
            db.add(Message(conversation_id=a,role="assistant",content="x"*800000));db.commit()
        oversized=c.get(base+"?limit=50");self.assertEqual(oversized.status_code,413,oversized.text[:100])

    def test_completed_regenerate_persists_actual_file_without_rewriting(self):
        from conversations import desktop_context as ctx
        phase=0;file=None
        def choose(body):
            nonlocal file
            records=[json.loads(m["content"]) for m in body["messages"] if m["role"]=="tool"]
            if not phase:
                if not records:return calls("made","create_document",{"format":"md","title":"Original","content":"Created once."})
                file=records[-1]["file"]["file_id"];return {"role":"assistant","content":"Original created."}
            self.assertFalse(any(t["function"]["name"]=="create_document" for t in body["tools"]))
            if phase==1:
                self.assertEqual(records[-1]["file"]["file_id"],file)
                return {"role":"assistant","content":"Confirmed existing file."}
            self.assertEqual(records[-1]["error"]["code"],"file_unavailable")
            return {"role":"assistant","content":"Original file unavailable."}
        c,_=self.setup_model(choose);h=self.login(c);cid=self.conversation(c,h);base=f"/api/conversations/{cid}"
        with patch.object(routes,"ConversationLease",FixtureLease),patch.object(campus_artifacts,"_doc",wraps=campus_artifacts._doc) as writer:
            self.assertIn("Original created.",self.ask(c,h,cid,"Create a note.").text)
            row=c.get(base+"/messages").json()[-1];mid=row["id"]
            self.assertEqual(row["files"][0]["file_id"],file)
            with SessionLocal() as db:
                original=db.get(Message,mid);meta=dict(original.answer_json)
                meta[ctx.TOOLS_KEY][0]["at"]-=1200;at=meta[ctx.TOOLS_KEY][0]["at"]
                # JSON column changed by whole assignment, not a mutable in-place update.
                original.answer_json=meta
                from sqlalchemy.orm.attributes import flag_modified
                flag_modified(original,"answer_json");db.commit()
            phase=1
            response=self.ask(c,h,cid,"Retry.",retry_message_id=mid)
            self.assertIn("Confirmed existing file.",response.text)
            self.assertEqual(c.get(base+"/messages").json()[-1]["files"][0]["file_id"],file)
            self.assertEqual(c.get(base+f"/files/{file}/download").content,b"Created once.")
            with SessionLocal() as db:
                self.assertEqual(db.query(ChatFile).filter_by(conversation_id=cid).count(),1)
                self.assertEqual(db.get(Message,mid).answer_json[ctx.TOOLS_KEY][0]["at"],at)
                Path(db.get(ChatFile,file).path).unlink()
            phase=2
            self.assertIn("Original file unavailable.",self.ask(c,h,cid,"Retry.",retry_message_id=mid).text)
            self.assertEqual(c.get(base+"/messages").json()[-1]["files"],[])
            self.assertEqual(writer.call_count,1)

    def test_delete_scoped_bytes_only_after_commit_and_reports_failure(self):
        from agent.runtime.tools import results
        from artifacts import chat_files
        from database.db import Conversation
        from sqlalchemy.orm import Session
        c,_=self.setup_model(lambda body:{"role":"assistant","content":"ok"});h=self.login(c)
        a=self.conversation(c,h);b=self.conversation(c,h);d=self.conversation(c,h);transient=self.conversation(c,h)
        files={}
        for cid in (a,b,d,transient):
            r=c.post(f"/api/conversations/{cid}/documents",headers=h,json={"format":"md","title":"Note","content":"Keep separate."})
            self.assertEqual(r.status_code,200,r.text);file=r.json()["file"]["file_id"]
            with SessionLocal() as db:
                row=db.get(ChatFile,file);files[cid]=Path(row.path);owner=row.user_id
            results.externalize({"status":"success","data":{"example":"large synthetic result"}},user_id=owner,conversation_id=cid,tool="exams",threshold=1)
        root=results.ROOT/str(owner)
        with patch.object(routes,"ConversationLease",FixtureLease):
            # Failed transaction cannot remove on-disk data.
            with patch.object(Session,"commit",side_effect=RuntimeError("synthetic commit failure")):
                try:r=c.delete(f"/api/conversations/{d}",headers=h)
                except RuntimeError:pass
                else:self.assertGreaterEqual(r.status_code,500)
            self.assertTrue(files[d].is_file());self.assertTrue((root/str(d)).is_dir())
            with SessionLocal() as db:self.assertIsNotNone(db.get(Conversation,d))
            deleted=c.delete(f"/api/conversations/{a}",headers=h)
            self.assertEqual(deleted.json(),{"ok":True,"cleanup_complete":True})
            self.assertFalse(files[a].parent.exists());self.assertFalse((root/str(a)).exists())
            with SessionLocal() as db:self.assertEqual(db.query(ChatFile).filter_by(conversation_id=a).count(),0)
            self.assertTrue(files[b].exists());self.assertTrue((root/str(b)).exists())
            original_unlink=Path.unlink
            attempted=[]
            def briefly_locked(path,*args,**kwargs):
                if path==files[transient]:
                    attempted.append(path)
                    if len(attempted)==1:raise PermissionError("fixture transient lock")
                return original_unlink(path,*args,**kwargs)
            with patch.object(Path,"unlink",briefly_locked):
                cleaned=c.delete(f"/api/conversations/{transient}",headers=h)
            self.assertEqual(cleaned.json(),{"ok":True,"cleanup_complete":True})
            self.assertEqual(len(attempted),2);self.assertFalse(files[transient].exists())
            def locked(path,*args,**kwargs):
                if path==files[d]:raise PermissionError("fixture locked result")
                return original_unlink(path,*args,**kwargs)
            with patch.object(Path,"unlink",locked):
                partial=c.delete(f"/api/conversations/{d}",headers=h)
            self.assertEqual(partial.status_code,200)
            self.assertEqual(partial.json(),{"ok":True,"cleanup_complete":False,"warning":"conversation_deleted_disk_cleanup_incomplete"})
            self.assertTrue(files[d].exists());self.assertFalse((root/str(d)).exists())
            with SessionLocal() as db:self.assertIsNone(db.get(Conversation,d))
            self.assertEqual(c.delete(f"/api/conversations/{d}",headers=h).status_code,404)
            self.assertTrue(files[d].exists());self.assertTrue(files[b].exists())
            # A different real synthetic account cannot delete B's known server ID.
            self.assertEqual(c.post("/api/auth/logout",headers=h).status_code,200)
            username="fixture-captcha"
            challenge=c.post("/api/auth/school/challenge",json={"username":username}).json()["challenge_id"]
            login=c.post("/api/auth/school/login",json={"username":username,"challenge_id":challenge,
                   "password":"fixture-password","captcha":"3141"})
            self.assertEqual(login.status_code,200,login.text)
            outside={"x-csrf-token":login.json()["csrf_token"]}
            self.assertEqual(c.delete(f"/api/conversations/{b}",headers=outside).status_code,404)
            self.assertTrue(files[b].exists());self.assertTrue((root/str(b)).exists())
            # Temporary fixture cleanup owns this leftover on teardown.

    def test_first_answer_title_and_concurrent_manual_rename(self):
        import asyncio,threading,httpx
        from verify_native_react_http import reply
        from conversations import titles
        phase=0
        def choose(body):
            if phase==0:raise httpx.ConnectError("fixture unavailable")
            return {"role":"assistant","content":"Successful answer."}
        c,_=self.setup_model(choose);h=self.login(c)
        with patch.object(routes,"ConversationLease",FixtureLease):
            a=self.conversation(c,h,"新建会话");base=f"/api/conversations/{a}"
            self.assertIn('"error"',self.ask(c,h,a,"Failed question.").text)
            current=lambda cid:next(x["title"] for x in c.get("/api/conversations").json() if x["id"]==cid)
            self.assertEqual(current(a),"新建会话")
            phase=1
            prompt=c.get(base+"/messages").json()[-1]["id"]
            response=self.ask(c,h,a,"Retry.",retry_message_id=prompt)
            self.assertIn("Successful answer.",response.text);self.assertEqual(current(a),titles.placeholder_title("Failed question."))
            frames=[json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: {")]
            self.assertEqual(next(row["conversation"]["title"] for row in frames if "message_id" in row),current(a))
            self.assertIn("Successful answer.",self.ask(c,h,a,"Second different title.").text)
            self.assertEqual(current(a),titles.placeholder_title("Failed question."))
            b=self.conversation(c,h,"新建会话");entered=threading.Event();release=threading.Event();responses=[]
            model=self.app.state.desktop_full.dashscope_live
            async def block(req):
                entered.set()
                if not await asyncio.to_thread(release.wait,5):raise RuntimeError("fixture rename timed out")
                return reply({"role":"assistant","content":"Delayed answer."},True)
            model._transport=httpx.MockTransport(block)
            worker=threading.Thread(target=lambda:responses.append(self.ask(c,h,b,"Delayed first question.")))
            worker.start()
            try:
                self.assertTrue(entered.wait(4))
                renamed=c.patch(f"/api/conversations/{b}",headers=h,json={"title":"Manual label"})
                self.assertEqual(renamed.status_code,200,renamed.text)
            finally:
                release.set();worker.join(6)
            self.assertFalse(worker.is_alive());self.assertEqual(current(b),"Manual label")
            self.assertIn("Delayed answer.",responses[0].text)

if __name__=="__main__":
    names=("test_exact_file_content_type_and_verified_bytes","test_history_cursor_byte_bound_and_complete_singleton",
           "test_completed_regenerate_persists_actual_file_without_rewriting","test_delete_scoped_bytes_only_after_commit_and_reports_failure",
           "test_first_answer_title_and_concurrent_manual_rename")
    raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(unittest.TestSuite(DesktopContracts(n) for n in names)).wasSuccessful())
