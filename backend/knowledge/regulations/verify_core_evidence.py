"""Behavioral examples at the public-evidence transport seam, with offline scorer."""
import unittest
from unittest.mock import patch
from knowledge.regulations.desktop_turn import public_payload
from knowledge.regulations.related import related_materials


def parent(revision, section, text="The workshop requires a booking."):
    return dict(title="Workshop policy", heading_path=["Workshop policy", "Bookings"],
                doc_id="workshop", version_id=revision, section_id=section,
                text=text, highlights=[])


class PublicEvidence(unittest.TestCase):
    def test_identical_text_in_distinct_editions_keeps_both_identities(self):
        rows = [parent("winter", "winter-booking"), parent("spring", "spring-booking")]
        with patch('knowledge.regulations.related.local_scores', return_value=[2., 1.]):
            actual = public_payload(related_materials("Workshop booking",dict(status="ok",cards=rows)))
        self.assertEqual(actual["regulations_status"], "ok")
        self.assertEqual([(r.get("doc_id"), r.get("version_id"), r.get("section_id"),r["text"])
                          for r in actual["regulation_cards"]],
                         [("workshop","winter","winter-booking","The workshop requires a booking."),
                          ("workshop","spring","spring-booking","The workshop requires a booking.")])

    def test_ingestion_allows_same_heading_in_two_editions(self):
        from knowledge.regulations.contextual import assemble
        from knowledge.regulations.contracts import SectionRecord
        def edition(when):
            return SectionRecord(doc_id="workshop", version_id=when, section_id="book-"+when,
                                 title="Workshop policy", source_file=when, source_url=None,
                                 issue_date=None, effective_date=None, version_status="historical",
                                 applicability="unverified", heading_path=("Workshop policy","Bookings"),
                                 text="The workshop requires a booking.",start_line=1,end_line=1,pdf_pages=())
        entries=[edition(x) for x in ("autumn","summer")]
        snapshot=assemble(entries,[],{"book-autumn":"Booking policy","book-summer":"Booking policy"},[])
        self.assertEqual([c.parent_section_id for c in snapshot.children], ["book-autumn","book-summer"])
        self.assertEqual([r.version_id for r in snapshot.records], ["autumn","summer"])

    def test_asking_permission_about_a_location_is_not_requesting_occupancy(self):
        from knowledge.regulations.search import search_regulations
        record={**parent("v1","book"), "title":"社团活动", "text":"社团借教室排练，应由指导教师签字。"}
        response=search_regulations("想用空教室排练要找谁签字？",[record])
        self.assertEqual(response["status"],"ok")
        for question in ("明天下午哪间空教室没有课？","查查现在教学楼里的空教室","我明天的课表是什么？"):
            with self.subTest(question=question):
                self.assertEqual(search_regulations(question,[record])["status"],"out_of_scope")

    def test_explicit_version_remains_binding_across_three_ranking_views(self):
        from knowledge.regulations.search import search_regulations
        from knowledge.regulations.search import HybridIndex
        wanted=parent("v2","summer");other=parent("v1","winter")
        # Real in-memory BM25/BGE hybrid interface. Any old edition is ineligible regardless of rank.
        records=[dict(r,version=r["version_id"]) for r in (wanted,other)]
        children=[dict(child_id=r["section_id"],parent_section_id=r["section_id"],text=r["text"],
                       search_text=r["text"],start_char=0,end_char=len(r["text"])) for r in records]
        index=HybridIndex(children,[[0.,1.],[1.,0.]],lambda _:[1.,0.])
        got=search_regulations("Booking",records,related=True,ranking_queries=("Appointments","Reservation times"),
                               constraints={"version":"v2"}, hybrid=index)
        self.assertEqual([r["section_id"] for r in got["cards"]],["summer"])
        self.assertEqual(got["goal_channels"],[("Appointments",(("workshop","v2","summer"),)),
                                               ("Reservation times",(("workshop","v2","summer"),))])

    def test_a_fitting_paragraph_does_not_hide_an_undeliverable_top_parent(self):
        large=parent("v1","long","X"*4001); small=parent("v1","small","A relevant, shorter section.")
        with patch('knowledge.regulations.related.local_scores',return_value=[3.,1.]):
            delivery=public_payload(related_materials("Workshop",dict(status="ok",cards=[large,small])))
        self.assertEqual(delivery["regulations_status"],"partial")
        self.assertEqual([r["text"] for r in delivery["regulation_cards"]],["A relevant, shorter section."])
        self.assertIn("完整",delivery["text"])

    def test_rewrite_outage_is_telemetry_not_a_new_statement_in_the_answer(self):
        from knowledge.regulations.desktop_turn import PublicReply
        evidence={"text":"The workshop requires a booking.","regulations_status":"ok","regulation_cards":[]}
        turn=PublicReply(evidence,"fallback")
        self.assertEqual(turn.display()["text"], "The workshop requires a booking.")
        self.assertEqual(turn.rewrite_state, "fallback")

    def test_an_incomplete_provenance_is_not_downgraded_to_a_legacy_card(self):
        row=parent("v1","book"); del row["version_id"]
        forwarded=public_payload(dict(regulations_status="ok",regulation_cards=[row],text="OK"))
        self.assertEqual((forwarded["regulations_status"],forwarded["regulation_cards"]),("clarify",[]))

    def test_conflicting_bodies_for_one_stable_source_require_identity_resolution(self):
        first=parent("v1","s"); second=dict(first,text="A different original.")
        with patch('knowledge.regulations.related.local_scores', return_value=[2.]):
            got=related_materials("Workshop",dict(status="ok",cards=[first,second]))
        self.assertEqual((got["regulations_status"],got["regulation_cards"]),("clarify",[]))

    def test_an_identical_conflict_label_in_another_edition_is_not_a_missing_witness(self):
        """Only copies of the test-owned SQLite live in a temporary directory."""
        import hashlib, json, sqlite3, tempfile
        from pathlib import Path
        from core.config import settings
        from knowledge.regulations.contextual import source_notes
        with tempfile.TemporaryDirectory(prefix="guet-source-identity-") as work:
            folder=Path(work).resolve()
            assert folder.parent==Path(tempfile.gettempdir()).resolve()
            dbfile=folder/"snapshot.db"
            with sqlite3.connect(dbfile) as db:
                db.executescript("CREATE TABLE snapshot(schema_version); INSERT INTO snapshot VALUES (3);"
                                 "CREATE TABLE evidence(payload); CREATE TABLE source_conflict(ordinal,payload);")
                for n,version in enumerate(("v1","v2")):
                    rows=[parent(version,f"{version}-{i}","全国计算机等级考试二级考试") for i in (1,2)]
                    if n==0:first=rows
                    db.executemany("INSERT INTO evidence VALUES (?)",[(json.dumps(r),) for r in rows])
                    db.execute("INSERT INTO source_conflict VALUES (?,?)",(n,json.dumps(dict(
                        code="X3",issue="演示原件记载不同",evidence_ids=[r["section_id"] for r in rows]))))
            db.close()
            fingerprint=hashlib.sha256(dbfile.read_bytes()).hexdigest()
            with patch.object(settings,"regulations_snapshot_path",str(dbfile)), \
                 patch("knowledge.regulations.dashscope_sai.APPROVED_SNAPSHOT",fingerprint):
                show=lambda cards:source_notes(dict(regulation_cards=cards,regulations_status="ok",text=""),
                                               "计算机二级怎么算分？")
                complete=show(first)
                self.assertTrue(complete.get("source_conflict"))
                self.assertEqual(complete["regulations_status"],"ok")
                self.assertEqual(show(first[:1])["regulations_status"],"partial")
                self.assertFalse(show([{**first[0],"version_id":"unknown"}]).get("source_conflict",False))
