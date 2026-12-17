"""Read-only lab operations except Dify's normal query/chat history."""
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import build_opener, ProxyHandler, Request
from uuid import UUID

from check_pilot import NoRedirect

ROOT = Path(__file__).resolve().parents[1]
LAB = "http://127.0.0.1:8081"
A0 = "ad401a549884790b21a11800737d08a615452c9aee9dd1e4c601a19c4bf83cfe"
A1 = "31fd6e149d4649b8c1dc6bd4c5f75c6d2a452a425f6a0735412f897b07ecece4"
SOURCE = "22fae83e74b5016209af27e8fad61e2691ae7d813032f80a44658e31efa35389"
DOC = ROOT / "tests/datasets/test-manual.txt"
REFERENCE = ROOT / "infra/morphology/reference/a1_original.py"
ALIAS = "установить=установка"
PROFILES = ("A0", "A1", "B", "C", "C+")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def digest(value):
    return sha(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode())


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def integrity():
    raw = REFERENCE.read_bytes()
    blob = hashlib.sha1(b"blob 1303\0" + raw).hexdigest()
    if (len(raw), sha(raw), blob) != (1303, A1, "07d7067908c0a1173fd5144540fbb2ba947027d8"):
        raise ValueError("A1 integrity")
    if len(DOC.read_bytes()) != 954 or sha(DOC.read_bytes()) != SOURCE:
        raise ValueError("source integrity")


def uuid(value):
    if str(UUID(str(value))) != value:
        raise ValueError("Expected canonical UUID")
    return value


def validate(cfg):
    safe_values(cfg)
    template = read(ROOT / "configs/rag006-experiment.example.json")
    if cfg.keys() != template.keys() or cfg["verified_settings"].keys() != template["verified_settings"].keys():
        raise ValueError("Unexpected configuration fields")
    if cfg["base_url"] != LAB or cfg["profile"] not in PROFILES:
        raise ValueError("Only 127.0.0.1:8081 and known profiles are allowed")
    uuid(cfg["dataset_id"])
    uuid(cfg["document_id"])
    if type(cfg["keyword_limit"]) != int or cfg["keyword_limit"] < 1:
        raise ValueError("Invalid keyword limit")
    if not isinstance(cfg["protected_terms"], str):
        raise ValueError("Invalid protected terms")


def call(cfg, path, body=None, app=False):
    validate(cfg)
    key = os.getenv("DIFY_API_KEY" if app else "DIFY_KNOWLEDGE_API_KEY")
    if not key:
        raise ValueError("Missing local Dify credential")
    request = Request(LAB + "/v1/" + path, data=None if body is None else json.dumps(body).encode(),
                      headers={"Authorization": "Bearer " + key, "Content-Type":"application/json"})
    try:
        with build_opener(ProxyHandler({}), NoRedirect()).open(request, timeout=100) as response:
            result = response.read(8_000_001)
            if len(result) > 8_000_000 or any(os.environ[k].encode() in result for k in
                    ("DIFY_API_KEY", "DIFY_KNOWLEDGE_API_KEY") if os.getenv(k)):
                raise ValueError("Unsafe or excessive response")
            decoded = json.loads(result)
            safe_values(decoded)
            return decoded
    except HTTPError as exc:
        raise ValueError(f"Dify HTTP {exc.code}") from None
    except (TimeoutError, URLError, OSError):
        raise ValueError("Dify timeout or connection failure") from None


def safe_values(value):
    """Reject reflected credentials even when JSON transport used Unicode escapes."""
    text = json.dumps(value, ensure_ascii=False)
    if any(os.getenv(k) and os.environ[k] in text for k in ("DIFY_API_KEY","DIFY_KNOWLEDGE_API_KEY")):
        raise ValueError("Credential-like content rejected")
    if re.search(r"(?i)bearer\s+[a-z0-9._-]{8,}|(?:app|dataset)-[A-Za-z0-9]{20,}",text):
        raise ValueError("Credential-like content rejected")


def normalize(text):
    return " ".join(text.lstrip("\ufeff").split())


def verify_snapshot(snap):
    rows = snap["segments"]
    if len(rows) != 5 or [r["logical_id"] for r in rows] != [f"Chunk-{i:02}" for i in range(1,6)]:
        raise ValueError("Expected five ordered logical segments")
    if normalize(" ".join(r["content"] for r in rows)) != normalize(DOC.read_text(encoding="utf-8-sig")):
        raise ValueError("Segments do not reproduce the synthetic document")
    if snap["origin"] == "dify_export":
        uuid(snap["dataset_id"])
        uuid(snap["document_id"])
        if len({uuid(r["uuid"]) for r in rows}) != 5:
            raise ValueError("Duplicate segment UUID")
        for i,r in enumerate(rows,1):
            if (r["position"] != i or r["document_id"] != snap["document_id"] or
                    r["status"] != "completed" or r["enabled"] is not True or
                    r["sha256"] != sha(r["content"].encode()) or not isinstance(r["keywords"],list)):
                raise ValueError("Incomplete or corrupt segment")
    elif snap["origin"] != "specification_fixture":
        raise ValueError("Unknown corpus origin")
    return rows


def export(cfg):
    path = f'datasets/{cfg["dataset_id"]}/documents/{cfg["document_id"]}/segments'
    rows = []
    for page in range(1,7):
        response = call(cfg, f"{path}?page={page}&limit=5")
        if response["total"] != 5 or response["page"] != page:
            raise ValueError("Unexpected corpus size or page")
        for s in response["data"]:
            rows.append(dict(logical_id=f'Chunk-{s["position"]:02}', uuid=uuid(s["id"]),
                             **{k:s[k] for k in ("content","position","document_id","keywords","status","enabled")},
                             sha256=sha(s["content"].encode())))
        if not response["has_more"]:
            break
    snap = dict(origin="dify_export",dataset_id=cfg["dataset_id"],document_id=cfg["document_id"],
                segments=sorted(rows,key=lambda s:s["position"]))
    verify_snapshot(snap)
    return snap


def profile_probe(cfg):
    """Read only allowlisted settings from the three local lab containers."""
    validate(cfg)
    expected = {"A0":A0,"A1":A1}.get(cfg["profile"], sha((ROOT/"infra/morphology/handler.py").read_bytes()))
    code = ("import hashlib,json,os;from pathlib import Path;"
            "p=Path('/app/api/core/rag/datasource/keyword/jieba/jieba_keyword_table_handler.py');"
            "print(json.dumps([hashlib.sha256(p.read_bytes()).hexdigest(),"
            "[os.getenv(k,'') for k in ('RAG_MORPH_MODE','RAG_MORPH_ALIASES','RAG_KEY_LIMIT','RAG_PROTECTED_TERMS')]]))")
    records = {}
    def docker(*args):
        return subprocess.check_output(["docker",*args],text=True,timeout=25,stderr=subprocess.DEVNULL).strip()
    if not docker("context","inspect","--format","{{.Endpoints.docker.Host}}").startswith(("unix://","npipe://")) or os.getenv("DOCKER_HOST"):
        raise ValueError("Use the local Docker context")
    gateway = docker("ps","-q","--filter","label=com.docker.compose.project=rag006-synthetic",
                     "--filter","label=com.docker.compose.service=nginx").splitlines()
    if len(gateway) != 1 or not any(line.endswith("127.0.0.1:8081") or line.endswith("0.0.0.0:8081")
                                    for line in docker("port",gateway[0]).splitlines()):
        raise ValueError("Port 8081 is not bound to the lab gateway")
    for service in ("api","worker","worker_beat"):
        ids = docker("ps","-q","--filter","label=com.docker.compose.project=rag006-synthetic",
                     "--filter",f"label=com.docker.compose.service={service}").splitlines()
        if len(ids) != 1:
            raise ValueError("Expected one running lab container per service")
        image = docker("inspect","--format","{{.Image}}",ids[0])
        h, env = json.loads(docker("exec",ids[0],"python","-c",code))
        if h != expected or (cfg["profile"] in ("B","C","C+") and
            [env[0] or "C",env[1],env[2] or "priority",env[3]] !=
            [cfg["profile"][0],ALIAS if cfg["profile"]=="C+" else "","priority",cfg["protected_terms"]]):
            raise ValueError("Container handler mismatch")
        records[service] = {"image":image,"handler_sha256":h}
    if len({r["image"] for r in records.values()}) != 1:
        raise ValueError("Container images differ")
    return records
