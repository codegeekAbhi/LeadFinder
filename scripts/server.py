"""Local newline-delimited MCP stdio service for LeadFinder."""
import json
import os
from pathlib import Path
import sys

ROOT = Path(os.getenv("LEADFINDER_ROOT", str(Path(__file__).resolve().parents[1] / "engine")))
sys.path.insert(0, str(ROOT))
from batch import enrich_batch
from smtp_checks import check
from jsonschema import validate
from jsonschema.exceptions import ValidationError

CONTACT = {"type": "object", "properties": {
    "linkedin_url": {"type": "string"}, "full_name": {"type": "string"}, "name": {"type": "string"},
    "company": {"type": "string"}, "website": {"type": "string"}, "email": {"type": "string"},
    "sources": {"type": "array", "items": {"type": "string"}, "maxItems": 8}},
    "additionalProperties": False}
TOOLS = [
    {"name": "find_work_emails",
     "description": "Match and research up to 40 professional contacts using local evidence and public sources. Returns confidence and evidence. Saves lookup results locally.",
     "inputSchema": {"type": "object", "required": ["contacts"], "properties": {
         "contacts": {"type": "array", "items": CONTACT, "minItems": 1, "maxItems": 40},
         "refresh": {"type": "boolean"}}, "additionalProperties": False},
     "annotations": {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": True}},
    {"name": "check_work_email",
     "description": "Optional SMTP envelope check for one work address. Contacts its MX and tests a random recipient for catch-all detection. Returns server acceptance separately from person ownership. Requires a sender controlled by the user.",
     "inputSchema": {"type": "object", "required": ["email", "sender"], "properties": {
         "email": {"type": "string"}, "sender": {"type": "string"}}, "additionalProperties": False},
     "annotations": {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": True}}
]


def dispatch(request):
    method = request.get("method")
    if method == "initialize":
        version = request.get("params", {}).get("protocolVersion", "2024-11-05")
        if version not in {"2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"}:
            version = "2024-11-05"
        return {"protocolVersion": version, "capabilities": {"tools": {}},
                "serverInfo": {"name": "leadfinder", "version": "2.1.0"},
                "instructions": "Find professional emails with evidence. Inferred candidates require review. SMTP acceptance does not verify person ownership. Saves local lookup results."}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": TOOLS}
    if method == "tools/call":
        params = request.get("params", {})
        tool = next((item for item in TOOLS if item["name"] == params.get("name")), None)
        if not tool:
            raise ValueError("Unknown tool")
        arguments = params.get("arguments", {})
        validate(arguments, tool["inputSchema"])
        try:
            if tool["name"] == "find_work_emails":
                result = enrich_batch(arguments["contacts"], refresh=arguments.get("refresh", False))
            else:
                result = check(arguments["email"], arguments["sender"])
            return {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}],
                    "isError": False}
        except Exception as error:
            return {"content": [{"type": "text", "text": str(error)}], "isError": True}
    raise ValueError("Unsupported method")


def main():
    for line in sys.stdin:
        if len(line) > 1_000_000:
            continue
        request = None
        try:
            request = json.loads(line)
            if not isinstance(request, dict) or request.get("jsonrpc") != "2.0":
                raise ValueError("Expected a JSON-RPC object")
            if "id" not in request:
                continue
            result = dispatch(request)
            response = {"jsonrpc": "2.0", "id": request["id"], "result": result}
        except (ValueError, TypeError, ValidationError) as error:
            response = {"jsonrpc": "2.0", "id": request.get("id") if isinstance(request, dict) else None,
                        "error": {"code": -32602, "message": str(error)[:300]}}
        sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
