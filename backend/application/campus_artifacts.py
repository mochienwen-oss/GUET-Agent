"""Desktop artifact module: a conversation-owned fixed data/work product seam.

Only upload bytes and structured data cross this seam. No arbitrary paths, code,
web requests, macro execution or model-generated scripts.
"""
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from typing import Literal
import io
import re
import zipfile
import csv

from fastapi import APIRouter, Depends, File, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, Response
from sqlalchemy.orm import Session
from artifacts import chat_export, chat_files
from artifacts.routes import _cited_sources, _owned_message, _quote
from artifacts.sheets.schemas import Compute, Describe, TableCompute, TableDescribe
from artifacts.document import Document
from artifacts.sheets.tool import compute_table, describe_table
from conversations.access import owned_conversation
from core.errors import ApiError
from database.db import User, get_db
from security.auth import require_auth
from security.uploads import read_limited, validate_office_archive

router = APIRouter()
CID = r'[1-9][0-9]{0,14}'
ID = r'[0-9a-f]{32}'
PREFIX = rf'/api/conversations/{CID}'
ROUTES = {
    'POST': [r'/files', rf'/files/{ID}/(?:describe|compute)', r'/documents'],
    'GET': [rf'/files/{ID}/download', rf'/messages/{CID}/export/(?:docx|md)'],
}

def allows(method, path):
    return any(re.fullmatch(PREFIX + tail, path) is not None for tail in ROUTES.get(method, ()))


def scope(stack: ExitStack, state_dir: Path):
    root = state_dir / 'chat_files'
    stack.enter_context(patch.object(chat_files, 'STORAGE_ROOT', root))


TOOLS = {
    'describe_table': (TableDescribe, 'Describe the explicitly selected Excel or CSV attachment; no local paths.'),
    'compute_table': (TableCompute, 'Compute group statistics, weighted scores, missing values or duplicates on an explicitly selected Excel/CSV attachment.'),
    'create_document': (Document, 'Generate a Word or Markdown file from supplied content.'),
}


def _owned(db,user,cid,file_id,*,suffixes=None, role=None):
    owned_conversation(db,user,cid)
    if not re.fullmatch(ID,file_id):
        raise ApiError(404,'file_not_found')
    try:
        row=chat_files.get(db,file_id,user_id=user.id,conversation_id=cid)
        suffix=Path(row.filename).suffix.lower()
        root=chat_files.STORAGE_ROOT.resolve()
        expected=root/str(cid)/(file_id+suffix)
        if Path(row.path).resolve()!=expected or expected.resolve()!=expected:
            raise chat_files.FileNotAvailable('invalid_storage')
        if suffixes and suffix not in suffixes or role and row.role!=role:
            raise chat_files.FileNotAvailable('wrong_file_type')
        return row
    except chat_files.FileNotAvailable:
        raise ApiError(404,'file_not_found') from None


def _normalize_table(data, name):
    # Limits on coordinate range, not merely compressed size.
    suffix=Path(name).suffix.lower()
    if suffix=='.csv':
        value,_=chat_files._decode_csv(data)
        rows=csv.reader(io.StringIO(value))
        for n,row in enumerate(rows):
            if n>10000 or len(row)>128 or any(len(c)>16000 for c in row):
                raise ApiError(400,'table_dimensions_exceeded')
    elif suffix=='.xlsx':
        validate_office_archive(name,data)
        import openpyxl
        from xml.etree.ElementTree import iterparse
        from openpyxl.utils.cell import coordinate_from_string,column_index_from_string
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if any(n.startswith('xl/externalLinks/') or n.lower().endswith('vbaproject.bin') for n in z.namelist()):
                raise ApiError(400,'external_links_or_macros_not_supported')
            for name in z.namelist():
                if not re.fullmatch(r'xl/worksheets/sheet[0-9]+\.xml',name): continue
                with z.open(name) as xml:
                    for _,element in iterparse(xml,events=('end',)):
                        tag=element.tag.rsplit('}',1)[-1]
                        if tag=='c' and 'r' in element.attrib:
                            column,row=coordinate_from_string(element.attrib['r'])
                            if row>10001 or column_index_from_string(column)>128: raise ApiError(400,'table_dimensions_exceeded')
                        if tag=='row' and int(element.attrib.get('r','0'))>10001: raise ApiError(400,'table_dimensions_exceeded')
                        element.clear()
        book=openpyxl.load_workbook(io.BytesIO(data),read_only=True,keep_links=False)
        try:
            if len(book.worksheets)>20: raise ApiError(400,'table_dimensions_exceeded')
            for sheet in book.worksheets:
                # Reset dimensions so falsely declared small ranges do not evade limits.
                sheet.reset_dimensions()
                for n,row in enumerate(sheet.iter_rows()):
                    if n>10000 or len(row)>128:
                        raise ApiError(400,'table_dimensions_exceeded')
        finally:
            book.close()
    else:
        raise ApiError(400,'unsupported_file_type')


def _result(db,user,cid,name,data):
    row=chat_files.save_result(db,user_id=user.id,conversation_id=cid,filename=name,data=data)
    return {'status':'success','data':{'filename':row.filename},'file':chat_files.public(row)}


def _doc(db,user,cid,body):
    owned_conversation(db,user,cid)
    if not body.content.strip(): raise ApiError(400,'empty_document')
    data=chat_export.docx_bytes(body.content,title=body.title) if body.format=='docx' else chat_export.markdown_bytes(body.content)
    return _result(db,user,cid,body.title+'.'+body.format,data)


def _table(db,user,cid,file_id,body,compute=False):
    _owned(db,user,cid,file_id,suffixes={'.xlsx','.csv'},role='upload')
    ctx=SimpleNamespace(user_id=user.id,conversation_id=cid)
    try:
        kwargs=body.model_dump(exclude={'file_id'})
        result=(compute_table(ctx,file_id,**kwargs) if compute else describe_table(ctx,file_id,**kwargs))
        # Dates and scalar types must be JSON serializable.
        return jsonable_encoder(result)
    except (ValueError, TypeError, OSError, KeyError) as error:
        raise ApiError(400,'table_operation_failed') from None


def execute(name,args,*,db,user,conversation_id,selected_attachment_ids=()):
    if name not in TOOLS: raise ApiError(400,'unknown_artifact_tool')
    body=TOOLS[name][0].model_validate(args)
    if name in ('describe_table','compute_table'):
        if body.file_id not in selected_attachment_ids: raise ApiError(404,'attachment_not_selected')
        return _table(db,user,conversation_id,body.file_id,body,compute=name=='compute_table')
    return _doc(db,user,conversation_id,body)


@router.post('/conversations/{cid}/files')
async def upload(cid:int,file:UploadFile=File(...),user:User=Depends(require_auth),db:Session=Depends(get_db)):
    owned_conversation(db,user,cid)
    data=await read_limited(file,chat_files.MAX_UPLOAD_BYTES)
    try:
        _normalize_table(data,file.filename or '')
        row=chat_files.save_bytes(db,user_id=user.id,conversation_id=cid,filename=file.filename or '',data=data)
    except ApiError: raise
    except Exception:
        raise ApiError(400,'invalid_table_file') from None
    return {'file':chat_files.public(row)}


@router.get('/conversations/{cid}/files/{file_id}/download')
def download(cid:int,file_id:str,user:User=Depends(require_auth),db:Session=Depends(get_db)):
    row=_owned(db,user,cid,file_id,suffixes={'.xlsx','.csv','.docx','.md'})
    return FileResponse(row.path,filename=row.filename,media_type='application/octet-stream')


@router.post('/conversations/{cid}/files/{file_id}/describe')
def describe(cid:int,file_id:str,body:Describe,user:User=Depends(require_auth),db:Session=Depends(get_db)):
    return _table(db,user,cid,file_id,body)


@router.post('/conversations/{cid}/files/{file_id}/compute')
def compute(cid:int,file_id:str,body:Compute,user:User=Depends(require_auth),db:Session=Depends(get_db)):
    if body.file_id and body.file_id!=file_id: raise ApiError(400,'file_id_mismatch')
    return _table(db,user,cid,file_id,body,compute=True)


@router.post('/conversations/{cid}/documents')
def document(cid:int,body:Document,user:User=Depends(require_auth),db:Session=Depends(get_db)):
    return _doc(db,user,cid,body)


@router.get('/conversations/{cid}/messages/{mid}/export/{format}')
def export_message(cid:int,mid:int,format:Literal['docx','md'],user:User=Depends(require_auth),db:Session=Depends(get_db)):
    conv=owned_conversation(db,user,cid); message=_owned_message(db,conv,mid)
    if message.role!='assistant' or not message.content.strip(): raise ApiError(400,'no_exportable_answer')
    payload=chat_export.docx_bytes(message.content,title=conv.title,sources=_cited_sources(message)) if format=='docx' else chat_export.markdown_bytes(message.content)
    name=chat_export.filename_for(message.id,format,conv.title)
    return Response(content=payload,media_type='application/octet-stream',headers={'Content-Disposition':"attachment; filename*=UTF-8''"+_quote(name)})
