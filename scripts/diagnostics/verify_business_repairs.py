"""Actual HTTP/native tool coverage for the three narrowly scoped business repairs.

Synthetic school session, temporary storage, mocked native-model transport only.
"""
import io
import json
import sys
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import verify_native_react_http as native
from verify_native_react_http import FixtureLease, calls, routes
from application import campus_real_local as impl
from artifacts.sheets.schemas import TableCompute
from database.db import SessionLocal, Conversation
from agent.runtime.tools import results
from notifications.mail import BEIJING

class BusinessRepairs(unittest.TestCase):
    def setup_fixture(self, decide=lambda body: {"role":"assistant","content":"Fixture reply."}):
        fixture = native.NativeHTTP("test_normal_text_without_tool_protocol")
        self.addCleanup(fixture.doCleanups)
        self.fixture = fixture
        client, _ = fixture.setup_model(decide)
        headers = fixture.login(client)
        lease = patch.object(routes, "ConversationLease", FixtureLease)
        lease.start()
        self.addCleanup(lease.stop)
        return client, headers

    def test_upcoming_exam_cache_recomputed_without_school_refresh(self):
        c,h = self.setup_fixture()
        today = datetime.now(BEIJING).date()
        early = datetime.combine(today, datetime.min.time(), tzinfo=BEIJING).replace(hour=10)
        late = early + timedelta(hours=5)
        original = impl._synthetic_table
        def fixture(term=None):
            raw = original(term)
            item = raw["activities"][0]
            raw["activities"] = [
                {**item, "courseName":"Timed", "lessonId":"one", "isExam":True,
                 "examTime":f"{today} 12:00"},
                {**item, "courseName":"Date only", "lessonId":"two", "isExam":True,
                 "examTime":str(today)},
                {**item, "courseName":"Unknown", "lessonId":"three", "isExam":True},
            ]
            raw["courseRemarks"] = []
            return raw
        def clock(moment):
            return patch.object(impl,"utcnow",return_value=moment.astimezone(UTC).replace(tzinfo=None))
        with patch.object(impl,"_synthetic_table",side_effect=fixture) as synchronized:
            with clock(early):
                first = c.get("/api/campus/exams")
            self.assertEqual(first.status_code,200,first.text)
            items = {row["course"]:row for row in first.json()["items"]}
            self.assertEqual(set(items),{"Timed","Date only","Unknown"})
            self.assertEqual(items["Timed"]["when"],f"{today}T12:00:00+08:00")
            self.assertIsNone(items["Date only"]["when"])
            self.assertIsNone(items["Unknown"]["when"])
            with clock(late):
                after = c.get("/api/campus/exams")
                self.assertEqual(after.status_code,200,after.text)
                self.assertEqual({row["course"] for row in after.json()["items"]},{"Date only","Unknown"})
                self.assertTrue(all(row["when"] is None for row in after.json()["items"]))
                self.assertEqual(synchronized.call_count,1)
            with clock(late+timedelta(days=1)):
                tomorrow = c.get("/api/campus/exams").json()["items"]
                self.assertEqual({row["course"] for row in tomorrow},{"Unknown"})
                self.assertEqual(synchronized.call_count,1)
            self.assertEqual(c.post("/api/auth/logout",headers=h,json={}).status_code,200)
            self.assertEqual(c.get("/api/campus/exams").status_code,401)

    def test_native_classroom_complete_and_scoped_existing_pagination(self):
        active={}
        def decide(body):
            result = next((m for m in body["messages"] if m["role"]=="tool" and
                           m["tool_call_id"]==active["call_id"]),None)
            if result is None:
                return calls(active["call_id"],active["name"],active["args"])
            active["observed"]=json.loads(result["content"])
            return {"role":"assistant","content":"Read the fixture result."}
        c,h = self.setup_fixture(decide)
        def create():
            return c.post("/api/conversations",headers=h,json={"title":"Fixture"}).json()["id"]
        cid=create()
        serial=0
        def call(name,args,conv=cid):
            nonlocal serial
            serial+=1
            active.clear()
            active.update(call_id=f"fixture_{serial:03d}",name=name,args=args)
            response=c.post("/api/chat",headers=h,json={"conversation_id":conv,
                "message":"Read fixture campus data.","outbound_consent":True})
            self.assertEqual(response.status_code,200,response.text)
            self.assertIn("Read the fixture result.",response.text)
            return active["observed"]
        def rooms(query,token):
            self.assertTrue(token)
            groups = [[dict(code=f"R{i:04d}",name=f"Room {i}",seats=50,
                            remark="fixture detail " * 4) for i in range(1+g*count,1+(g+1)*count)]
                      for g in range(group_count)]
            return dict(date=query.date.isoformat(),end_date=query.end_date.isoformat(),
                        weekdays=[],units=["1"],summary=dict(total=count*group_count,
                        buildings=[dict(name=f"Building {i+1}",rooms=group) for i,group in enumerate(groups)]))
        args={"date":datetime.now(BEIJING).date().isoformat(),"units":[1]}
        with patch.object(impl.classrooms,"query_free_classrooms",side_effect=rooms):
            count,group_count=41,1
            small=call("free_classrooms",args)
            self.assertEqual(small["status"],"success",small)
            self.assertEqual(small["counts"],{"total_rooms":41,"room_details":41})
            actual=small["data"]["summary"]["buildings"][0]["rooms"]
            self.assertEqual([r["code"] for r in actual],[f"R{i:04d}" for i in range(1,42)])
            count,group_count=6,31
            large=call("free_classrooms",args)
            self.assertEqual(large["status"],"success",large)
            self.assertEqual(large["counts"],{"total_rooms":186,"room_details":186})
            self.assertTrue(large["data"]["truncated"])
            ref=large["data"]["result_ref"]
            parts=[];offset=0
            for _ in range(20):
                page=call("read_tool_result",{"ref":ref,"offset":offset,"limit":8000})
                self.assertEqual(page["status"],"success",page)
                data=page["data"]
                self.assertEqual(data["offset"],offset)
                parts.append(data["text"])
                self.assertGreater(data["next_offset"],offset)
                offset=data["next_offset"]
                if not data["truncated"]:break
            else:self.fail("Result pagination did not terminate")
            complete=json.loads("".join(parts))["data"]["summary"]
            self.assertEqual(complete["total"],186)
            self.assertEqual(len(complete["buildings"]),31)
            self.assertEqual(sum(len(g["rooms"]) for g in complete["buildings"]),186)
            self.assertEqual(complete["buildings"][-1]["rooms"][-1]["code"],"R0186")
            cross=call("read_tool_result",{"ref":ref},create())
            self.assertEqual(cross["error"]["code"],"not_found")
            # Age only this test fixture's actual persisted result; no clock race.
            with SessionLocal() as db:
                uid=db.get(Conversation,cid).user_id
            path=results.ROOT/str(uid)/str(cid)/(ref+".json")
            envelope=json.loads(path.read_text(encoding="utf-8"))
            envelope["created_at"]-=601
            path.write_text(json.dumps(envelope,ensure_ascii=False),encoding="utf-8")
            expired=call("read_tool_result",{"ref":ref})
            self.assertEqual(expired["error"]["code"],"observation_expired")
            another=call("free_classrooms",args)["data"]["result_ref"]
            self.assertEqual(c.post("/api/auth/logout",headers=h,json={}).status_code,200)
            h=self.fixture.login(c)
            stale=call("read_tool_result",{"ref":another})
            self.assertEqual(stale["error"]["code"],"observation_expired")

    def test_duplicates_exact_csv_and_excel_rows_or_existing_column(self):
        from openpyxl import Workbook, load_workbook
        state={}
        def decide(body):
            if state.get("file_id"):
                observed=next((m for m in body["messages"] if m["role"]=="tool"
                               and m["tool_call_id"]=="sheet_duplicates"),None)
                if observed is None:
                    return calls("sheet_duplicates","compute_table",{"file_id":state["file_id"],"operation":"duplicates"})
                state["observed"]=json.loads(observed["content"])
            return {"role":"assistant","content":"Read the fixture table."}
        c,h=self.setup_fixture(decide)
        cid=c.post("/api/conversations",headers=h,json={"title":"Fixture"}).json()["id"]
        path=f"/api/conversations/{cid}"
        def upload(name,body,mime):
            r=c.post(path+"/files",headers=h,files={"file":(name,body,mime)})
            self.assertEqual(r.status_code,200,r.text)
            return path+"/files/"+r.json()["file"]["file_id"]
        def compute(file_path,**args):
            r=c.post(file_path+"/compute",headers=h,json={"operation":"duplicates",**args})
            self.assertEqual(r.status_code,200,r.text)
            self.assertEqual(r.json()["status"],"success")
            download=c.get(path+"/files/"+r.json()["file"]["file_id"]+"/download")
            self.assertEqual(download.status_code,200)
            book=load_workbook(io.BytesIO(download.content),data_only=True)
            try:return list(book.active.values)
            finally:book.close()
        csv=b"id,value\n01,1\n01,1\n1,1\n02,NA\n02,\n03,\n03,\n04,0\n04,\n"
        file=upload("fixture.csv",csv,"text/csv")
        rows=compute(file)
        self.assertEqual(rows[0],("id","value","\u51fa\u73b0\u6b21\u6570"))
        self.assertEqual(rows[1:],[("01","1",2),("03",None,2)])
        column=compute(file,id_column="id")
        self.assertEqual(dict(column[1:]),{"01":2,"02":2,"03":2,"04":2})
        self.assertEqual(c.get(file+"/download").content,csv)
        # A provider-native tool_call omitting id_column must execute the same
        # authorized operation and make its result available in owned history.
        state["file_id"]=file.rsplit("/",1)[1]
        turn=c.post("/api/chat",headers=h,json={"conversation_id":cid,"message":"Find duplicate whole rows.",
            "outbound_consent":True,"attachments":[state["file_id"]]})
        self.assertIn("Read the fixture table.",turn.text)
        self.assertEqual(state["observed"]["status"],"success",state["observed"])
        history=c.get(path+"/messages").json()
        artifact=history[-1]["files"][0]
        downloaded=c.get(path+"/files/"+artifact["file_id"]+"/download")
        self.assertEqual(downloaded.status_code,200)
        result=load_workbook(io.BytesIO(downloaded.content),data_only=True)
        try:self.assertEqual(list(result.active.values)[1:],rows[1:])
        finally:result.close()
        book=Workbook()
        book.active.append(["id","value"])
        for row in [("01",None),("01",None),(1,None),(True,None),(2,0),(2,0),(2,False),("NA",0),("",0)]:
            book.active.append(row)
        buf=io.BytesIO();book.save(buf);book.close()
        body=buf.getvalue()
        file=upload("fixture.xlsx",body,"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        rows=compute(file)
        self.assertEqual(rows[1:],[("01",None,2),(2,0,2)])
        self.assertEqual(c.get(file+"/download").content,body)
        # The same optional field set is exposed to the native model.
        payload=TableCompute.model_validate({"file_id":"a"*32,"operation":"duplicates"})
        self.assertIsNone(payload.id_column)
        schema=TableCompute.model_json_schema()
        self.assertNotIn("id_column",schema.get("required",[]))
        for rule in schema.get("allOf",[]):
            self.assertNotIn("id_column",rule.get("then",{}).get("required",[]))

    def test_duplicates_column_preserves_native_excel_types_and_ignores_blank_cells(self):
        from openpyxl import Workbook, load_workbook
        c,h=self.setup_fixture()
        cid=c.post("/api/conversations",headers=h,json={"title":"Typed columns"}).json()["id"]
        path=f"/api/conversations/{cid}"
        book=Workbook();book.active.append(["code","row_label"])
        for i,value in enumerate([1,1,"1",1.0,True,True,None,None,"",2]):
            book.active.append([value,f"row {i+1}"])
        buf=io.BytesIO();book.save(buf);book.close();body=buf.getvalue()
        uploaded=c.post(path+"/files",headers=h,files={"file":("typed.xlsx",body,
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
        self.assertEqual(uploaded.status_code,200,uploaded.text)
        original=path+"/files/"+uploaded.json()["file"]["file_id"]
        response=c.post(original+"/compute",headers=h,json={"operation":"duplicates","id_column":"code"})
        self.assertEqual(response.status_code,200,response.text)
        downloaded=c.get(path+"/files/"+response.json()["file"]["file_id"]+"/download")
        self.assertEqual(downloaded.status_code,200)
        result=load_workbook(io.BytesIO(downloaded.content),data_only=True)
        try:rows=list(result.active.values)
        finally:result.close()
        self.assertEqual(rows[0],("值","出现次数"))
        # Do not let Python True == 1 mask a regression in emitted cell types.
        self.assertEqual([(type(value),value,count) for value,count in rows[1:]],
                         [(int,1,3),(bool,True,2)])
        self.assertEqual(c.get(original+"/download").content,body)

if __name__=="__main__":
    unittest.main(verbosity=2)
