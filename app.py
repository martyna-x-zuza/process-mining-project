"""Web app.  Run: uvicorn app:app --port 8000   then open http://localhost:8000"""
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse

from decompose import decompose, load_dfg
from naming import llm_edge_labels, llm_names

HERE = Path(__file__).parent
load_dotenv(HERE / ".env")  # optional settings for LLM naming, see .env.example
FOLDERS = [HERE / "data", HERE / "logs"]   # sample files are taken from these folders (and their sub-folders)
EXT = (".xes", ".xes.gz", ".csv", ".csv.gz", ".bpmn", ".tgf")
app = FastAPI()


def sample_files():
    return sorted(str(f.relative_to(HERE)) for d in FOLDERS if d.is_dir()
                  for f in d.rglob("*") if f.is_file() and f.name.lower().endswith(EXT))


@lru_cache(maxsize=4)
def cached_dfg(path, mtime):  # big logs take a while to parse: do it once, not on every slider move
    return load_dfg(path, Path(path))


@app.get("/")
def index():
    return FileResponse(HERE / "static" / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/api/samples")
def samples():
    return sample_files()


@app.post("/api/decompose")
async def api_decompose(file: UploadFile | None = File(None), sample: str = Form(""),
                        max_size: int = Form(7), noise: float = Form(0.0), llm: bool = Form(False)):
    try:
        if file is not None and file.filename:
            name = file.filename
            edges, freq = load_dfg(name, await file.read())
        elif sample in sample_files():
            path = HERE / sample
            name = path.name
            edges, freq = cached_dfg(str(path), path.stat().st_mtime)
        else:
            raise ValueError("Choose a sample or upload a file")
        if not freq:
            raise ValueError("No activities found in the file")
        result = decompose(edges, freq, max_size, noise)
    except Exception as e:
        raise HTTPException(400, f"Could not process the file: {e}")
    if llm:
        llm_names(result)
        if "llm_error" not in result:  # edge labels use the (new) names of the groups
            llm_edge_labels(result)
    result["name"] = name
    return result
