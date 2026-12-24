import io, os
from pathlib import Path
import tempfile, sys
_dll_handles=[os.add_dll_directory(os.environ[key]) for key in ('GUET_TEST_EXPAT_PATH','GUET_TEST_PIL_DLL_PATH') if os.environ.get(key)]
if os.environ.get('GUET_TEST_PIL_PATH'): sys.path.append(os.environ['GUET_TEST_PIL_PATH'])
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'backend'))
_db_tmp=tempfile.TemporaryDirectory()
os.environ['DATABASE_URL']='sqlite:///'+(Path(_db_tmp.name)/'artifact-test.db').as_posix()
from fastapi import FastAPI
from fastapi.testclient import TestClient
from fastapi.responses import JSONResponse
from contextlib import ExitStack
from database.db import Base, engine, SessionLocal, User, Conversation, Message, ChatFile, Session
from security.auth import create_token, csrf_for
from core.errors import ApiError
from application import campus_artifacts as a

def test_document_http():
    app=FastAPI()
    @app.exception_handler(ApiError)
    async def problem(request, exc): return JSONResponse({'error':exc.message},status_code=exc.status_code)
    app.include_router(a.router,prefix='/api')
    with tempfile.TemporaryDirectory() as state, ExitStack() as stack:
        a.scope(stack,Path(state))
        Base.metadata.create_all(engine,tables=[User.__table__,Session.__table__,Conversation.__table__,Message.__table__,ChatFile.__table__])
        with SessionLocal() as db:
            users=[User(username=x,password_hash='unused',name=x,auth_source='school') for x in ('artifact-owner','artifact-other')]
            db.add_all(users); db.flush()
            convs=[Conversation(user_id=users[0].id),Conversation(user_id=users[0].id),Conversation(user_id=users[1].id)]
            db.add_all(convs); db.commit(); ids=[c.id for c in convs]
            tokens=[create_token(db,u.id) for u in users]
            answer=Message(conversation_id=ids[0],role='assistant',content='# Actual saved answer\n\nExport this.')
            question=Message(conversation_id=ids[0],role='user',content='Not exportable')
            db.add_all([answer,question]);db.commit(); mid=answer.id; qid=question.id
        owner=TestClient(app,cookies={'sai_session':tokens[0]},headers={'x-csrf-token':csrf_for(tokens[0])}); other=TestClient(app,cookies={'sai_session':tokens[1]},headers={'x-csrf-token':csrf_for(tokens[1])})
        path=f'/api/conversations/{ids[0]}'
        result=owner.post(path+'/documents',json={'format':'docx','title':'Example','content':'# Heading\n\nMeaningful document.'})
        assert result.status_code==200,result.text
        obj=result.json()['file']['file_id']; url=f'/files/{obj}/download'
        from docx import Document
        downloaded=owner.get(path+url)
        assert downloaded.status_code==200
        assert 'Meaningful document.' in [p.text for p in Document(io.BytesIO(downloaded.content)).paragraphs]
        assert other.get(path+url).status_code==404
        assert owner.get(f'/api/conversations/{ids[1]}'+url).status_code==404
        assert owner.post(path+'/documents',json={'format':'md','title':'ok','content':'text','path':'C:/secret'}).status_code==422
        md=owner.post(path+'/documents',json={'format':'md','title':'Markdown','content':'# Heading\nBody Markdown.'}); assert md.status_code==200,md.text
        assert owner.get(path+'/files/'+md.json()['file']['file_id']+'/download').content==b'# Heading\nBody Markdown.'
        saved=owner.get(path+f'/messages/{mid}/export/md'); assert saved.status_code==200 and saved.content==b'# Actual saved answer\n\nExport this.'
        saved_word=owner.get(path+f'/messages/{mid}/export/docx'); assert saved_word.status_code==200
        assert 'Export this.' in [p.text for p in Document(io.BytesIO(saved_word.content)).paragraphs]
        assert other.get(path+f'/messages/{mid}/export/md').status_code==404
        assert owner.get(path+f'/messages/{qid}/export/md').status_code==400
        assert TestClient(app).get(path+url).status_code==401
        assert TestClient(app,cookies={'sai_session':tokens[0]}).post(path+'/documents',json={'format':'md','title':'No CSRF','content':'text'}).status_code==403
        sample=b'group,score,id\nA,10,01\nA,20,01\nB,30,02\n'
        upload=owner.post(path+'/files',files={'file':('scores.csv',sample,'text/csv')})
        assert upload.status_code==200,upload.text
        fid=upload.json()['file']['file_id']; file_path=path+'/files/'+fid
        assert other.post(file_path+'/describe',json={}).status_code==404
        assert owner.post('/api/conversations/%s/files/%s/describe'%(ids[1],fid),json={}).status_code==404
        desc=owner.post(file_path+'/describe',json={})
        assert desc.status_code==200,desc.text
        assert desc.json()['data']['rows']==3 and desc.json()['data']['columns']==['group','score','id']
        compute=owner.post(file_path+'/compute',json={'operation':'group_stats','group_by':['group'],'values':['score']})
        assert compute.status_code==200,compute.text
        from openpyxl import load_workbook,Workbook
        data=owner.get(path+'/files/'+compute.json()['file']['file_id']+'/download').content
        rows=list(load_workbook(io.BytesIO(data),data_only=True).active.values)
        assert rows[1][0:3]==('A',2,15) and rows[2][0:3]==('B',1,30),rows
        assert owner.get(file_path+'/download').content==sample
        assert owner.post(file_path+'/compute',json={'operation':'weighted','weights':{}}).status_code==422
        assert owner.post(file_path+'/compute',json={'operation':'missing','path':'C:/secret'}).status_code==422
        with SessionLocal() as db:
            user=db.query(User).filter_by(username='artifact-owner').one()
            try:
                a.execute('describe_table',{'file_id':fid},db=db,user=user,conversation_id=ids[0])
            except ApiError as e: assert e.status_code==404
            else: assert False,'Unselected file permitted'
            assert a.execute('describe_table',{'file_id':fid},db=db,user=user,conversation_id=ids[0],selected_attachment_ids=[fid])['data']['rows']==3
        b=Workbook(); b.active.append(['name','score']); b.active.append(['A',10]); b.active.append(['B','=1+2']); bio=io.BytesIO(); b.save(bio)
        excel=owner.post(path+'/files',files={'file':('formula.xlsx',bio.getvalue())})
        assert excel.status_code==200,excel.text
        excel_path=path+'/files/'+excel.json()['file']['file_id']
        assert owner.post(excel_path+'/compute',json={'operation':'missing'}).status_code==400
        assert owner.post(path+'/files',files={'file':('invalid.xlsx',b'not a workbook')}).status_code==400
        assert owner.post(path+'/decks',json={}).status_code==404
        assert set(a.TOOLS)=={'describe_table','compute_table','create_document'}
        assert not a.allows('POST',path+'/decks')
        assert not a.allows('GET',path+'/decks/'+'a'*32+'/preview/1')

if __name__ == '__main__':
    try:
        test_document_http()
    finally:
        engine.dispose()
        _db_tmp.cleanup()
    print('artifact HTTP PASS: Word/Markdown creation and saved-answer export; isolation/CSRF; CSV upload, structure, calculation and downloaded XLSX; selected IDs; uncached formula rejection; deferred routes absent')
