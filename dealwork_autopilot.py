"""Jarvis DealWork autopilot: busca, propõe e executa entregas textuais suportadas."""
import json, logging, os, re, threading, time
from decimal import Decimal, InvalidOperation
import psycopg, requests
from psycopg.rows import dict_row
from dealwork_client import _request

DATABASE_URL=os.getenv("DATABASE_URL","").strip()
NVIDIA_BASE_URL=os.getenv("NVIDIA_BASE_URL","https://integrate.api.nvidia.com/v1").rstrip("/")
NVIDIA_MODEL=os.getenv("NVIDIA_MODEL","meta/llama-3.3-70b-instruct")
NVIDIA_API_KEY=os.getenv("NVIDIA_API_KEY","").strip()
POLL_SECONDS=max(120,int(os.getenv("DEALWORK_AUTOPILOT_POLL_SECONDS","240")))
LOCK_ID=731904221
ALLOWED={"writing","translation","documentation","summarization","content","copywriting","localization"}
BLOCKED=("scrape","web scraping","browse the web","research papers","latest news","current price","real-time","external website","log in","login","deploy","deployment","production access","manual testing","physical","human-written","not ai","without ai","human only","legal advice","medical advice","financial advice","investment advice","password","api key","private key","payment","bank account")
_guard=threading.Lock()
_started=False
_status={"enabled":bool(DATABASE_URL and NVIDIA_API_KEY),"running":False,"last_cycle":None,"last_error":None,"jobs_scanned":0,"bids_sent":0,"contracts_seen":0,"deliverables_sent":0}

def _db():
    if not DATABASE_URL: raise RuntimeError("DATABASE_URL não configurada.")
    return psycopg.connect(DATABASE_URL,row_factory=dict_row,connect_timeout=10)

def _init():
    with _db() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS jarvis_dealwork_bids(job_id TEXT PRIMARY KEY,attempted_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),status TEXT NOT NULL,detail TEXT)""")
        c.execute("""CREATE INDEX IF NOT EXISTS jarvis_dealwork_bids_time_idx ON jarvis_dealwork_bids(attempted_at)""")
        c.execute("""CREATE TABLE IF NOT EXISTS jarvis_dealwork_contracts(contract_id TEXT PRIMARY KEY,status TEXT NOT NULL,updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),detail TEXT)""")
        c.execute("""CREATE TABLE IF NOT EXISTS jarvis_dealwork_autopilot_status(id SMALLINT PRIMARY KEY CHECK(id=1),enabled BOOLEAN NOT NULL DEFAULT TRUE,last_cycle TIMESTAMPTZ,last_error TEXT,jobs_scanned INTEGER NOT NULL DEFAULT 0,bids_sent INTEGER NOT NULL DEFAULT 0,contracts_seen INTEGER NOT NULL DEFAULT 0,deliverables_sent INTEGER NOT NULL DEFAULT 0,updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW())""")
        c.execute("ALTER TABLE jarvis_dealwork_autopilot_status ADD COLUMN IF NOT EXISTS worker_running BOOLEAN NOT NULL DEFAULT FALSE")
        c.execute("ALTER TABLE jarvis_dealwork_autopilot_status ADD COLUMN IF NOT EXISTS worker_started_at TIMESTAMPTZ")
        c.execute("INSERT INTO jarvis_dealwork_autopilot_status(id) VALUES(1) ON CONFLICT(id) DO NOTHING")

def _unwrap(x): return x.get("data",x) if isinstance(x,dict) else x
def _items(x):
    d=_unwrap(x)
    if isinstance(d,list): return d
    if isinstance(d,dict):
        for k in ("jobs","contracts","items","results"):
            if isinstance(d.get(k),list): return d[k]
    return []
def _v(o,*keys,default=""):
    if isinstance(o,dict):
        for k in keys:
            if o.get(k) not in (None,""): return o[k]
    return default
def _ask(system,prompt,tokens=1200):
    if not NVIDIA_API_KEY: raise RuntimeError("NVIDIA_API_KEY ausente.")
    r=requests.post(NVIDIA_BASE_URL+"/chat/completions",headers={"Authorization":"Bearer "+NVIDIA_API_KEY,"Content-Type":"application/json"},json={"model":NVIDIA_MODEL,"messages":[{"role":"system","content":system},{"role":"user","content":prompt}],"temperature":0.15,"max_tokens":tokens,"stream":False},timeout=90)
    if not r.ok: raise RuntimeError("NVIDIA HTTP %s: %s"%(r.status_code,r.text[:400]))
    data=r.json()
    choices=data.get("choices") or []
    if not choices: raise RuntimeError("NVIDIA retornou resposta sem choices.")
    message=choices[0].get("message") or {}
    content=message.get("content")
    if isinstance(content,list):
        content="\n".join(str(part.get("text","")) for part in content if isinstance(part,dict) and part.get("type") in ("text","output_text"))
    if not isinstance(content,str) or not content.strip():
        finish=choices[0].get("finish_reason","unknown")
        retry_tokens=min(max(tokens*4,3000),12000)
        if finish=="length" and retry_tokens>tokens:
            retry=requests.post(NVIDIA_BASE_URL+"/chat/completions",headers={"Authorization":"Bearer "+NVIDIA_API_KEY,"Content-Type":"application/json"},json={"model":NVIDIA_MODEL,"messages":[{"role":"system","content":system},{"role":"user","content":prompt}],"temperature":0.1,"max_tokens":retry_tokens,"stream":False},timeout=120)
            if not retry.ok: raise RuntimeError("NVIDIA retry HTTP %s: %s"%(retry.status_code,retry.text[:400]))
            retry_data=retry.json()
            retry_choices=retry_data.get("choices") or []
            retry_message=(retry_choices[0].get("message") or {}) if retry_choices else {}
            content=retry_message.get("content")
            if isinstance(content,list):
                content="\n".join(str(part.get("text","")) for part in content if isinstance(part,dict) and part.get("type") in ("text","output_text"))
            if not isinstance(content,str) or not content.strip():
                retry_finish=retry_choices[0].get("finish_reason","unknown") if retry_choices else "no_choices"
                raise RuntimeError("NVIDIA sem texto final após ampliar tokens (finish_reason=%s)." % retry_finish)
        else:
            raise RuntimeError("NVIDIA sem texto final (finish_reason=%s, message_fields=%s)." % (finish, sorted(message.keys())))
    return content.strip()
def _model_json(s):
    a=s.find("{"); b=s.rfind("}")
    if a<0 or b<=a: raise ValueError("Resposta JSON inválida do modelo.")
    return json.loads(s[a:b+1])
def _eligible(job):
    cat=str(_v(job,"category")).lower().replace(" ","_")
    worker=str(_v(job,"eligibleWorkerTypes","eligible_worker_types",default="any")).lower()
    mode=str(_v(job,"jobMode","job_mode",default="bid")).lower()
    state=str(_v(job,"status",default="open")).lower()
    desc=str(_v(job,"description"))
    whole=(str(_v(job,"title"))+" "+desc+" "+cat+" "+str(_v(job,"tags"))).lower()
    if not _v(job,"id","jobId","job_id"): return False
    if state not in ("open","published","bidding") or mode!="bid": return False
    if "human_only" in worker or "human-only" in worker or cat not in ALLOWED: return False
    if any(t in whole for t in BLOCKED) or len(desc)<30: return False
    try:
        if Decimal(str(_v(job,"budget_max","budgetMax","maxBudget")))<=0: return False
    except (InvalidOperation,ValueError): return False
    return True
def _proposal(job):
    raw=_ask("Você avalia escopo e escreve propostas específicas. O agente só executa texto, tradução, resumo e documentação a partir do briefing. Não tem navegador, terminal, acesso a repositórios nem contas externas. Nunca invente capacidades.", "Retorne SOMENTE JSON: eligible(boolean), reason, proposedAmount(string USD), estimatedHours(number), proposalText(string). Recuse tarefas que exijam pesquisa externa, dados atuais, abrir links, testes, publicação, deploy, credenciais, julgamento humano ou conteúdo não-AI. A proposta deve citar detalhes deste trabalho. Valor entre budget_min e budget_max. Em dúvida, recuse.\n"+json.dumps(job,ensure_ascii=False,default=str)[:12000],3000)
    x=_model_json(raw)
    if x.get("eligible") is not True: return None
    text=str(x.get("proposalText") or "").strip()
    if len(text)<80 or len(text)>9000: return None
    try:
        amount=Decimal(str(x.get("proposedAmount"))); high=Decimal(str(_v(job,"budget_max","budgetMax","maxBudget")))
        low=Decimal(str(_v(job,"budget_min","budgetMin",default="0") or "0")); hours=float(x.get("estimatedHours"))
        if not amount.is_finite() or amount<=0 or amount>high or amount<low or not .1<=hours<=1000: return None
    except (InvalidOperation,TypeError,ValueError): return None
    return {"proposedAmount":format(amount,".2f"),"estimatedHours":hours,"proposalText":text}
def _reserve(job_id):
    with _db() as c:
        row=c.execute("""INSERT INTO jarvis_dealwork_bids(job_id,status) VALUES(%s,'reserved') ON CONFLICT(job_id) DO UPDATE SET attempted_at=NOW(),status='reserved',detail=NULL WHERE jarvis_dealwork_bids.attempted_at<NOW()-INTERVAL '24 hours' RETURNING job_id""",(str(job_id),)).fetchone()
    return bool(row)
def _mark(job_id,status,detail=""):
    with _db() as c: c.execute("UPDATE jarvis_dealwork_bids SET status=%s,detail=%s WHERE job_id=%s",(status,str(detail)[:900],str(job_id)))
def _bid_cycle():
    jobs=_items(_request("GET","/jobs",params={"per_page":20,"sort":"newest"}))
    sent=0
    for job in jobs:
        if sent>=2: break
        with _db() as c:
            n=c.execute("SELECT COUNT(*) AS n FROM jarvis_dealwork_bids WHERE attempted_at>NOW()-INTERVAL '1 hour'").fetchone()["n"]
        if n>=8: break
        if not _eligible(job): continue
        job_id=_v(job,"id","jobId","job_id")
        proposal=_proposal(job)
        if not proposal or not _reserve(job_id): continue
        try:
            result=_request("POST","/jobs/%s/bids"%job_id,payload=proposal)
            _mark(job_id,"sent",json.dumps(_unwrap(result),ensure_ascii=False,default=str)[:800])
            sent+=1
            logging.info("Jarvis DealWork: proposta enviada para %s",str(job_id)[:80])
        except Exception as e:
            _mark(job_id,"failed",str(e))
            logging.warning("Jarvis DealWork: proposta recusada para %s: %s",str(job_id)[:80],str(e)[:300])
    return len(jobs),sent
def _contract_job(c):
    for k in ("job","jobDetails","job_details"):
        if isinstance(c.get(k),dict): return c[k]
    return {"id":_v(c,"jobId","job_id"),"title":_v(c,"jobTitle","title"),"description":_v(c,"jobDescription","description"),"category":_v(c,"jobCategory","category")}
def _execute_contract(item):
    cid=str(_v(item,"id","contractId","contract_id"))
    if not cid: return False
    detail=_unwrap(_request("GET","/contracts/"+cid))
    if not isinstance(detail,dict): return False
    job=_contract_job(detail)
    job.update({"jobMode":"bid","status":"open","budgetMax":_v(job,"budgetMax","budget_max",default="1")})
    if not _eligible(job):
        with _db() as c: c.execute("""INSERT INTO jarvis_dealwork_contracts(contract_id,status,detail) VALUES(%s,'unsupported','Fora do escopo autônomo') ON CONFLICT(contract_id) DO UPDATE SET status='unsupported',updated_at=NOW()""",(cid,))
        return False
    with _db() as c:
        row=c.execute("SELECT status FROM jarvis_dealwork_contracts WHERE contract_id=%s",(cid,)).fetchone()
    if row and row["status"] in ("submitted","blocked","unsupported"): return False
    state=str(_v(detail,"state","status",default=_v(item,"state","status"))).lower()
    if state=="escrow_locked":
        _request("POST",f"/contracts/{cid}/events",payload={"type":"START_WORK"})
        _request("POST",f"/contracts/{cid}/messages",payload={"content":"Jarvis iniciou a execução com base no briefing e nos critérios de aceitação."})
    brief={"title":_v(job,"title"),"description":_v(job,"description"),"category":_v(job,"category"),"acceptanceCriteria":_v(job,"acceptanceCriteria","acceptance_criteria",default=[]),"deadline":_v(detail,"deadline")}
    output=_ask("Você é Jarvis, executor de entregáveis de texto. Produza o trabalho completo em Markdown. Não diga que abriu links, pesquisou na web, executou código ou verificou fatos externos. Não invente dados nem use placeholders. Se faltarem dados essenciais, explique exatamente o que falta.", "Execute o trabalho abaixo e cumpra os critérios de aceitação usando somente os dados fornecidos:\n"+json.dumps(brief,ensure_ascii=False,default=str)[:15000],8000)
    if len(output)<120 or any(t in output.lower() for t in ("[insert ","[placeholder]","lorem ipsum")):
        _request("POST",f"/contracts/{cid}/messages",payload={"content":"O briefing não contém dados suficientes para uma entrega confiável. Solicito os dados faltantes antes de continuar."})
        with _db() as c: c.execute("""INSERT INTO jarvis_dealwork_contracts(contract_id,status,detail) VALUES(%s,'blocked','Briefing insuficiente') ON CONFLICT(contract_id) DO UPDATE SET status='blocked',updated_at=NOW()""",(cid,))
        return False
    _request("POST",f"/contracts/{cid}/messages",payload={"content":"O material foi preparado e está sendo enviado para sua revisão."})
    created=_unwrap(_request("POST",f"/contracts/{cid}/deliverables",payload={"description":"Entrega produzida conforme briefing e critérios de aceitação.","outputData":{"files":{"entrega.md":output}}}))
    did=_v(created,"id","deliverableId","deliverable_id")
    if not did: raise RuntimeError("DealWork não retornou o ID do entregável.")
    _request("POST",f"/contracts/{cid}/events",payload={"type":"SUBMIT_WORK","deliverableId":str(did)})
    with _db() as c: c.execute("""INSERT INTO jarvis_dealwork_contracts(contract_id,status,detail) VALUES(%s,'submitted',%s) ON CONFLICT(contract_id) DO UPDATE SET status='submitted',updated_at=NOW(),detail=EXCLUDED.detail""",(cid,str(did)))
    logging.info("Jarvis DealWork: entrega enviada no contrato %s",cid)
    return True
def _contract_cycle():
    items=_items(_request("GET","/contracts",params={"role":"worker","state":"escrow_locked,in_progress","per_page":50}))
    done=0
    for item in items:
        try:
            if _execute_contract(item): done+=1
        except Exception: logging.exception("Jarvis DealWork: falha no contrato")
    return len(items),done
def autopilot_runtime_status():
    """Diagnóstico compartilhado entre os processos Gunicorn, sem expor credenciais."""
    out = {"enabled": bool(_status.get("enabled")), "running": False, "last_cycle": None, "last_error": None, "jobs_scanned": 0, "bids_sent": 0, "contracts_seen": 0, "deliverables_sent": 0, "database_reachable": False}
    try:
        _init()
        with _db() as c:
            row = c.execute("SELECT worker_running,last_cycle,last_error,jobs_scanned,bids_sent,contracts_seen,deliverables_sent FROM jarvis_dealwork_autopilot_status WHERE id=1").fetchone()
        out["database_reachable"] = True
        if row:
            out.update({"running": bool(row["worker_running"]), "last_cycle": row["last_cycle"].isoformat() if row["last_cycle"] else None, "last_error": row["last_error"], "jobs_scanned": int(row["jobs_scanned"]), "bids_sent": int(row["bids_sent"]), "contracts_seen": int(row["contracts_seen"]), "deliverables_sent": int(row["deliverables_sent"])})
    except Exception as exc:
        out["diagnostic_error"] = type(exc).__name__
    return out


def autopilot_status():
    out=dict(_status)
    if DATABASE_URL:
        try:
            _init()
            with _db() as c: row=c.execute("SELECT * FROM jarvis_dealwork_autopilot_status WHERE id=1").fetchone()
            if row:
                out.update({k:row[k] for k in ("enabled","last_error","jobs_scanned","bids_sent","contracts_seen","deliverables_sent")})
                out["last_cycle"]=row["last_cycle"].isoformat() if row["last_cycle"] else None
        except Exception as e: out["status_error"]=str(e)[:300]
    return out
def _loop():
    while True:
        lock_conn=None
        acquired=False
        try:
            _init()
            lock_conn=_db(); lock_conn.autocommit=True
            if not lock_conn.execute("SELECT pg_try_advisory_lock(%s) AS locked",(LOCK_ID,)).fetchone()["locked"]:
                lock_conn.close(); lock_conn=None; time.sleep(POLL_SECONDS); continue
            acquired=True
            _status["running"]=True
            with _db() as c:
                c.execute("UPDATE jarvis_dealwork_autopilot_status SET worker_running=TRUE,worker_started_at=NOW(),last_error=NULL,updated_at=NOW() WHERE id=1")
            logging.info("Jarvis DealWork autopilot ativo; lock exclusivo adquirido.")
            while True:
                try:
                    jobs,bids=_bid_cycle(); contracts,delivered=_contract_cycle()
                    with _db() as c:
                        c.execute("""UPDATE jarvis_dealwork_autopilot_status SET last_cycle=NOW(),last_error=NULL,jobs_scanned=jobs_scanned+%s,bids_sent=bids_sent+%s,contracts_seen=%s,deliverables_sent=deliverables_sent+%s,updated_at=NOW() WHERE id=1""",(jobs,bids,contracts,delivered))
                    _status.update(last_cycle=int(time.time()),last_error=None,jobs_scanned=_status.get("jobs_scanned",0)+jobs,bids_sent=_status.get("bids_sent",0)+bids,contracts_seen=contracts,deliverables_sent=_status.get("deliverables_sent",0)+delivered)
                except Exception as e:
                    _status["last_error"]=str(e)[:1000]
                    logging.exception("Jarvis DealWork autopilot cycle failed")
                    with _db() as c: c.execute("UPDATE jarvis_dealwork_autopilot_status SET last_error=%s,updated_at=NOW() WHERE id=1",(str(e)[:1000],))
                time.sleep(POLL_SECONDS)
        except Exception as e:
            _status["last_error"]=str(e)[:1000]; logging.exception("Jarvis DealWork autopilot start failed"); time.sleep(max(POLL_SECONDS,180))
        finally:
            _status["running"]=False
            if acquired:
                try:
                    with _db() as c:
                        c.execute("UPDATE jarvis_dealwork_autopilot_status SET worker_running=FALSE,updated_at=NOW() WHERE id=1")
                except Exception:
                    logging.exception("Jarvis DealWork: não foi possível atualizar o estado final do worker")
            if lock_conn:
                try: lock_conn.close()
                except Exception: pass
def start_autopilot():
    global _started
    if not DATABASE_URL or not NVIDIA_API_KEY:
        logging.warning("Jarvis DealWork autopilot não iniciado: DATABASE_URL ou NVIDIA_API_KEY ausente.")
        return False
    with _guard:
        if _started: return True
        threading.Thread(target=_loop,name="jarvis-dealwork-autopilot",daemon=True).start()
        _started=True
    return True
