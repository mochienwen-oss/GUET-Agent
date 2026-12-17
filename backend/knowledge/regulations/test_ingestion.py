import json
import os
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch

from . import ingest
from .cli import main
from .contracts import CorpusError
from .index_store import build_index, load_index


class IngestionTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        dest = Path(temp.name)
        self.corpus = dest/"corpus"
        self.corpus.mkdir()
        self.output = dest/"index.sqlite"

    def pair(self, stem="a", body="Evidence", change=None):
        raw=("# Rules\n\n## Scope\n\n"+body+"\n").encode()
        m=dict(title="Rules",source_file=f"public/{stem}.pdf",source_urls=[],
               pdf_sha256=stem*64,markdown_sha256=ingest.digest(raw),issue_date="2025-04-10",
               effective_date=None,version_status="unverified",duplicate_of=None,document_number=None,
               release_gate="candidate_after_spot_check",status="auto_cleaned",total_pages=1,
               page_modes={"text":1},review_pages=[],sections=[dict(chunk_id="002",
               heading_path=["Rules","Scope"],pdf_pages=[1],markdown_heading_line=3,
               markdown_body_lines=[5,4+len(body.splitlines())])])
        if change:
            change(m)
        md=self.corpus/(stem+ingest.MD)
        meta=self.corpus/(stem+ingest.META)
        md.write_bytes(raw)
        meta.write_text(json.dumps(m),encoding="utf-8")
        return md,meta

    def test_immutable_table_evidence(self):
        body="| Group | | Score | Score |\n| --- | --- | --- | --- |\n| A | | 3 | 4 |\n| | B | 1 | |"
        self.pair(body=body)
        row=ingest.read_corpus(self.corpus).records[0]
        self.assertEqual(row.text,body)
        self.assertIn("[3] Score: 3 | [4] Score: 4",row.projections[0])
        self.assertTrue(row.projections[1].startswith("[1] Group:  | [2] B"))
        self.assertIsNone(row.effective_date)

    def test_long_prose_child_offsets(self):
        prose = ("\u4e00"*120+"\u3002"+"\u4e8c"*150+"\u3002"+"\u4e09"*145+"\uff1b")*4
        self.pair(body=prose)
        data = ingest.read_corpus(self.corpus)
        children = data.children
        self.assertGreater(len(children),3)
        self.assertEqual(len({c.child_id for c in children}),len(children))
        self.assertLessEqual(max(len(c.text) for c in children),ingest.CHILD_MAX_CHARS)
        self.assertEqual(children[0].start_char,0)
        self.assertEqual(children[-1].end_char,len(prose))
        for i,child in enumerate(children):
            self.assertEqual(child.text,prose[child.start_char:child.end_char])
            if i:
                self.assertLessEqual(children[i-1].end_char-child.start_char,ingest.CHILD_OVERLAP_CHARS)
                self.assertLessEqual(child.start_char,children[i-1].end_char)
        self.assertEqual(ingest.read_corpus(self.corpus).children,children)

    def test_child_tampering_is_rejected_on_read(self):
        self.pair()
        build_index(self.corpus,self.output)
        db = sqlite3.connect(self.output)
        try:
            with db:
                payload, = db.execute("SELECT payload FROM child_evidence WHERE ordinal=0").fetchone()
                child = json.loads(payload)
                child["parent_section_id"] = "unrelated-version:002"
                db.execute("UPDATE child_evidence SET payload=? WHERE ordinal=0",(json.dumps(child),))
        finally:
            db.close()
        with self.assertRaisesRegex(CorpusError,"parent pointer"):
            load_index(self.output)

    def test_idempotency_cli_and_failed_replace(self):
        self.pair()
        self.assertEqual(main(["build",str(self.corpus),str(self.output),"--dry-run"]),0)
        self.assertFalse(self.output.exists())
        before=build_index(self.corpus,self.output)
        self.assertEqual(main(["verify-index",str(self.output)]),0)
        with patch.object(os,"replace",side_effect=PermissionError("locked")) as replace:
            self.assertEqual(build_index(self.corpus,self.output),before)
            replace.assert_not_called()
            self.pair(body="Changed")
            with self.assertRaisesRegex(CorpusError,"not replaced"):
                build_index(self.corpus,self.output)
        self.assertEqual(load_index(self.output),before)
        self.assertEqual(list(self.output.parent.glob(".regulations-*")),[])

    def test_edit_hash_and_orphan(self):
        md,meta=self.pair()
        before=build_index(self.corpus,self.output)
        md.write_bytes(md.read_bytes()+b"changed")
        with self.assertRaisesRegex(CorpusError,"SHA-256"):
            build_index(self.corpus,self.output)
        self.assertEqual(load_index(self.output),before)
        meta.unlink()
        with self.assertRaisesRegex(CorpusError,"orphan"):
            ingest.read_corpus(self.corpus)

    def test_bad_span(self):
        self.pair(change=lambda m:m["sections"][0].update(markdown_body_lines=[5,6]))
        with self.assertRaisesRegex(CorpusError,"span"):
            ingest.read_corpus(self.corpus)

    def test_unsafe_source(self):
        self.pair(change=lambda m:m.update(source_file="../escape.pdf"))
        with self.assertRaisesRegex(CorpusError,"unsafe"):
            ingest.read_corpus(self.corpus)

    def test_ambiguous_revisions(self):
        self.pair()
        self.pair(stem="b")
        data=ingest.read_corpus(self.corpus)
        self.assertEqual(len({r.doc_id for r in data.records}),1)
        self.assertEqual(len({r.version_id for r in data.records}),2)
        self.assertEqual(len(data.diagnostics),1)
        self.pair(stem="b",change=lambda m:m.update(version_status="current"))
        with self.assertRaisesRegex(CorpusError,"independently verified"):
            ingest.read_corpus(self.corpus)

    def test_broken_table(self):
        self.pair(body="| A | B |\n| --- | --- |\n| x |")
        with self.assertRaisesRegex(CorpusError,"width"):
            ingest.read_corpus(self.corpus)

    @skipUnless(os.environ.get("GUET_REGULATIONS_TEST_CORPUS"),"real corpus not supplied")
    def test_real_corpus(self):
        data=build_index(Path(os.environ["GUET_REGULATIONS_TEST_CORPUS"]),self.output)
        self.assertEqual(len({r.version_id for r in data.records}),28)
        self.assertEqual(len(data.records),766)
        self.assertEqual(sum(len(r.projections) for r in data.records),152)
        self.assertEqual(load_index(self.output),data)
        parents = {r.section_id:r for r in data.records}
        self.assertEqual(len(data.children),1049)
        self.assertEqual(set(parents),{c.parent_section_id for c in data.children})
        self.assertEqual(sum(c.kind=="table_row" for c in data.children),152)
        for child in data.children:
            parent = parents[child.parent_section_id]
            self.assertEqual(child.text,parent.text[child.start_char:child.end_char])
            self.assertTrue(parent.section_id.startswith(parent.version_id+":"))
            self.assertTrue(parent.pdf_pages)
