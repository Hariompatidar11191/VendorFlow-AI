import os, uuid, tempfile
from datetime import datetime, timezone
from pathlib import Path
import streamlit as st
from supabase import create_client

ALLOWED_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg"}
def _config(key, default=None):
    value = os.getenv(key)
    if value: return value
    try: value = st.secrets.get(key, default)
    except Exception: value = default
    return value if value not in (None, "") else default

@st.cache_resource
def _client():
    url, key = _config("SUPABASE_URL"), _config("SUPABASE_SERVICE_ROLE_KEY")
    if not url or not key:
        raise RuntimeError("Add SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY to Streamlit Secrets.")
    return create_client(url, key)

def _bucket(): return _config("SUPABASE_STORAGE_BUCKET", "vendor-documents")
def _now(): return datetime.now(timezone.utc).isoformat()

def init_db():
    c = _client()
    c.table("vendors").select("vendor_id").limit(1).execute()
    c.table("processing_runs").select("run_id").limit(1).execute()

def create_vendor_submission(data, uploaded_files):
    c, now = _client(), _now()
    vendor_id, run_id = "V-"+uuid.uuid4().hex[:10].upper(), "RUN-"+uuid.uuid4().hex[:10].upper()
    docs = []
    try:
        for uploaded in uploaded_files:
            suffix = Path(uploaded.name).suffix.lower()
            if suffix not in ALLOWED_EXTENSIONS: raise ValueError(f"Unsupported file type: {suffix}")
            doc_id = "DOC-"+uuid.uuid4().hex[:10].upper()
            path = f"{run_id}/{doc_id}_{Path(uploaded.name).name.replace(' ', '_')}"
            c.storage.from_(_bucket()).upload(path, uploaded.getvalue(),
                file_options={"content-type": getattr(uploaded, "type", None) or "application/octet-stream", "upsert": "false"})
            docs.append({"document_id":doc_id,"run_id":run_id,"original_filename":uploaded.name,
                         "stored_path":path,"file_type":suffix,"uploaded_at":now})
        c.table("vendors").insert({"vendor_id":vendor_id,"company_name":data["company_name"],
            "contact_name":data.get("contact_name"),"email":data.get("email"),"pan":data.get("pan"),
            "gstin":data.get("gstin"),"bank_account":data.get("bank_account"),"ifsc":data.get("ifsc"),
            "country":data.get("country"),"created_at":now}).execute()
        c.table("processing_runs").insert({"run_id":run_id,"vendor_id":vendor_id,"status":"Submitted","started_at":now}).execute()
        if docs: c.table("documents").insert(docs).execute()
        add_execution_event(run_id,"Submission received","Completed",f"Vendor intake saved; {len(docs)} document(s) attached.")
        return run_id
    except Exception:
        for d in docs:
            try: c.storage.from_(_bucket()).remove([d["stored_path"]])
            except Exception: pass
        raise

def get_recent_runs(limit=100):
    c = _client()
    runs = c.table("processing_runs").select("run_id,vendor_id,status,started_at,completed_at,llm_provider,decision_reason").order("started_at",desc=True).limit(limit).execute().data or []
    if not runs: return []
    ids = list({r["vendor_id"] for r in runs})
    vendors = c.table("vendors").select("vendor_id,company_name").in_("vendor_id",ids).execute().data or []
    names = {v["vendor_id"]:v["company_name"] for v in vendors}
    run_ids = [r["run_id"] for r in runs]
    docs = c.table("documents").select("run_id").in_("run_id",run_ids).execute().data or []
    counts = {}
    for d in docs: counts[d["run_id"]] = counts.get(d["run_id"],0)+1
    for r in runs:
        r["company_name"] = names.get(r["vendor_id"],"Unknown vendor")
        r["document_count"] = counts.get(r["run_id"],0)
    return runs

def get_run_context(run_id):
    c = _client()
    row = c.table("processing_runs").select("run_id,vendor_id,vendors(company_name,contact_name,email,pan,gstin,bank_account,ifsc,country)").eq("run_id",run_id).single().execute().data
    if not row: raise ValueError("Processing run not found")
    vendor = {"run_id":row["run_id"],"vendor_id":row["vendor_id"],**(row.get("vendors") or {})}
    rows = c.table("documents").select("original_filename,stored_path,file_type").eq("run_id",run_id).execute().data or []
    temp = Path(tempfile.mkdtemp(prefix=f"vendorflow_{run_id}_"))
    docs = []
    for i,d in enumerate(rows):
        content = c.storage.from_(_bucket()).download(d["stored_path"])
        local = temp / f"{i}_{Path(d['original_filename']).name}"
        local.write_bytes(content)
        docs.append({**d,"stored_path":str(local)})
    return vendor, docs

def add_execution_event(run_id,stage,status,details):
    _client().table("execution_events").insert({"event_id":"EVT-"+uuid.uuid4().hex[:10].upper(),
        "run_id":run_id,"stage":stage,"status":status,"details":details,"created_at":_now()}).execute()

def save_validation_results(run_id,results):
    if not results: return
    now=_now()
    rows=[{"validation_id":"VAL-"+uuid.uuid4().hex[:10].upper(),"run_id":run_id,
        "check_name":r["check_name"],"result":r["result"],"details":r.get("details"),"created_at":now} for r in results]
    _client().table("validation_results").insert(rows).execute()

def update_run(run_id,status,reason,provider=None):
    _client().table("processing_runs").update({"status":status,"decision_reason":reason,
        "llm_provider":provider,"completed_at":_now()}).eq("run_id",run_id).execute()

def get_run_events(run_id):
    return _client().table("execution_events").select("stage,status,details,created_at").eq("run_id",run_id).order("created_at").execute().data or []

def get_run_validations(run_id):
    return _client().table("validation_results").select("check_name,result,details,created_at").eq("run_id",run_id).order("created_at").execute().data or []

def save_run_result(run_id,result):
    _client().table("run_results").upsert({"run_id":run_id,"result":result,"updated_at":_now()}).execute()

def get_run_result(run_id):
    response=_client().table("run_results").select("result").eq("run_id",run_id).maybe_single().execute()
    return (response.data or {}).get("result")
