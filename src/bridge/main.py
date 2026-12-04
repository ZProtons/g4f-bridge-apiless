import json, sys, time, uuid, argparse, logging
from datetime import datetime, timezone

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.middleware.cors import CORSMiddleware

from .utils import (
    ALL_TARGETS, TARGET_CHOICES,
    _run_preflight_checks, _detect_config_conflicts,
    _safe_write_json, setup_logging,
    _detect_installed_targets,
    increment_requests, decrement_requests, log_request_status,
)
from .native_g4f import NativeProviderError, create_chat_completion, normalize_chunk, normalize_completion

from .models import (
    MODEL_MAP, CLAUDE_MODEL_MAP, ACTIVE_MODELS,
    get_all_models, get_catalog_models, select_diverse_models,
    interactive_model_selection, test_model_live, _resolve_model,
)
from .translate import (
    _anthropic_to_openai, _normalize_openai_messages,
    _openai_to_anthropic,
    _anthropic_response_to_openai,
    _anthropic_event_to_openai_chunks,
    _chunk_text,
    _openai_chunk_to_anthropic_events,
    _openai_response_to_anthropic,
    _gemini_to_openai,
    _openai_to_gemini_response,
    _openai_chunk_to_gemini_chunk,
    _responses_to_openai,
    _openai_to_responses_response,
    _openai_chunk_to_responses_events,
)
from ..configs import opencode, claude_code, codex, cursor, antigravity

logger = logging.getLogger("g4f-bridge")

PORT = 1337

def _req_id(request):
    return getattr(request.state, 'req_id', '--------')

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.middleware("http")
async def track_requests(request: Request, call_next):
    req_id = uuid.uuid4().hex[:8]
    request.state.req_id = req_id
    increment_requests()
    log_request_status()
    start = time.time()
    response = await call_next(request)

    body_iterator = getattr(response, "body_iterator", None)
    if body_iterator is None:
        # Non-streaming response — body already fully rendered.
        elapsed = time.time() - start
        decrement_requests()
        logger.info(f"[{req_id}] {request.method} {request.url.path} completed in {elapsed:.2f}s")
        log_request_status()
        return response

    async def counting_body():
        try:
            async for chunk in body_iterator:
                yield chunk
        finally:
            elapsed = time.time() - start
            decrement_requests()
            logger.info(f"[{req_id}] {request.method} {request.url.path} completed in {elapsed:.2f}s")
            log_request_status()

    response.body_iterator = counting_body()
    return response

@app.get("/v1/models")
async def list_models(request: Request):
    is_anthropic = "anthropic-version" in request.headers or "anthropic" in request.headers.get("user-agent", "").lower()
    now_iso = datetime.now(timezone.utc).isoformat()
    now_ts = int(time.time())
    models = []
    claude_entries = []
    seen_claude_names = set()
    for label, m in MODEL_MAP.items():
        if ACTIVE_MODELS and label not in ACTIVE_MODELS:
            continue
        display = label.split(":")[-1].split("/")[-1] if ":" in label or "/" in label else label
        provider_tag = label.split(":")[0] if ":" in label else m.get("backend", "?")
        display_name = f"{provider_tag} {display}"
        models.append({
            "id": label,
            "display_name": display_name,
            "object": "model",
            "created": now_ts,
            "owned_by": m.get("backend", "bridge"),
            "type": "model",
            "created_at": now_iso,
            "capabilities": {"image_input": {"supported": bool(m.get("vision", False))}},
        })
        claude_name = f"claude-{display}"
        if claude_name not in seen_claude_names and claude_name != label:
            seen_claude_names.add(claude_name)
            claude_entries.append({
                "id": claude_name,
                "display_name": display_name,
                "object": "model",
                "created": now_ts,
                "owned_by": m.get("backend", "bridge"),
                "type": "model",
                "created_at": now_iso,
                "capabilities": {"image_input": {"supported": bool(m.get("vision", False))}},
            })
    all_entries = models + claude_entries
    return {"object": "list", "data": all_entries}

@app.post("/v1/messages/count_tokens")
async def anthropic_count_tokens(request: Request):
    try:
        payload = await request.json()
        messages = payload.get("messages", [])
        system = payload.get("system", "")
        total_chars = len(str(system))
        for msg in messages:
            content = msg.get("content", "")
            if isinstance(content, str):
                total_chars += len(content)
            elif isinstance(content, list):
                for block in content:
                    if isinstance(block, dict):
                        total_chars += len(str(block.get("text", "")))
                        total_chars += len(str(block.get("content", "")))
        estimated_tokens = max(1, total_chars // 4)
        return {"input_tokens": estimated_tokens}
    except Exception as e:
        return JSONResponse(status_code=500, content={
            "type": "error",
            "error": {"type": "api_error", "message": str(e)}
        })

@app.post("/v1/messages")
async def anthropic_messages(request: Request):
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={
            "type": "error",
            "error": {"type": "invalid_request_error", "message": "Invalid JSON body"}
        })

    requested_label = payload.get("model", "")
    logger.info(f"[{_req_id(request)}] [Anthropic] Incoming request for model: '{requested_label}'")

    if "thinking" in payload:
        logger.debug("Stripping 'thinking' field")
        del payload["thinking"]
    if "context_management" in payload:
        logger.debug("Stripping 'context_management' field")
        del payload["context_management"]
    if "output_config" in payload:
        logger.debug("Stripping 'output_config' field")
        del payload["output_config"]

    model_obj = _resolve_model(requested_label)
    if model_obj is None:
        logger.warning(f"Rejected: Model '{requested_label}' is not recognized.")
        return JSONResponse(status_code=400, content={
            "type": "error",
            "error": {"type": "invalid_request_error", "message": f"Model '{requested_label}' not recognized."}
        })
    backend = model_obj["backend"]
    actual_model_id = model_obj["id"]

    # Native G4F execution: translate Anthropic input locally, then call G4F's
    # explicitly mapped provider classes. No gateway URL or key is involved.
    if model_obj.get("native"):
        openai_payload = _anthropic_to_openai(payload)
        openai_payload["model"] = actual_model_id
        openai_payload["stream"] = payload.get("stream", False)
        try:
            result = await create_chat_completion(openai_payload, model_obj)
            if payload.get("stream", False):
                msg_id = f"msg_{uuid.uuid4().hex[:24]}"
                completion_id = f"chatcmpl-{uuid.uuid4().hex}"
                created = int(time.time())

                async def native_anthropic_stream():
                    is_first = True
                    try:
                        async for item in result:
                            chunk = normalize_chunk(item, requested_label, completion_id, created)
                            events, is_first = _openai_chunk_to_anthropic_events(
                                chunk, msg_id, requested_label, is_first
                            )
                            for event in events:
                                yield f"event: {event['type']}\ndata: {json.dumps(event)}\n\n".encode("utf-8")
                        yield f"event: message_stop\ndata: {json.dumps({'type': 'message_stop'})}\n\n".encode("utf-8")
                    except Exception as exc:
                        logger.exception("Native G4F Anthropic stream failed")
                        error = {"type": "error", "error": {"type": "api_error", "message": str(exc)}}
                        yield f"event: error\ndata: {json.dumps(error)}\n\n".encode("utf-8")

                return StreamingResponse(native_anthropic_stream(), media_type="text/event-stream")

            response = normalize_completion(result, requested_label)
            return JSONResponse(content=_openai_response_to_anthropic(response, requested_label))
        except NativeProviderError as exc:
            logger.warning("Native G4F provider resolution failed: %s", exc)
            return JSONResponse(status_code=503, content={
                "type": "error", "error": {"type": "api_error", "message": str(exc)}
            })
        except Exception as exc:
            logger.exception("Native G4F Anthropic completion failed")
            return JSONResponse(status_code=502, content={
                "type": "error", "error": {"type": "api_error", "message": str(exc)}
            })

    if not model_obj.get("native"):
        return JSONResponse(status_code=501, content={
            "error": "Only native, API-less G4F provider/model pairs are supported by this bridge."
        })

@app.get("/v1beta/models")
async def gemini_list_models():
    models = []
    for label, m in MODEL_MAP.items():
        models.append({
            "name": f"models/{label}",
            "displayName": label,
            "description": f"{m.get('backend', 'bridge')} model proxied via bridge",
            "supportedGenerationMethods": ["generateContent", "streamGenerateContent"]
        })
    return {"models": models}

@app.api_route("/v1beta/models/{model_path:path}", methods=["GET", "POST"])
async def gemini_router(request: Request, model_path: str):
    if request.method == "GET":
        return await gemini_list_models()

    if ":generateContent" in model_path:
        return await gemini_generate_content(request, model_path, stream=False)
    elif ":streamGenerateContent" in model_path:
        return await gemini_generate_content(request, model_path, stream=True)
    else:
        return JSONResponse(status_code=400, content={
            "error": {"code": 400, "message": "Unknown action in path", "status": "INVALID_ARGUMENT"}
        })

async def gemini_generate_content(request: Request, model_path: str, stream=False):
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={
            "error": {"code": 400, "message": "Invalid JSON body", "status": "INVALID_ARGUMENT"}
        })

    model_label = model_path.split("/models/")[-1] if "/models/" in model_path else model_path
    model_label = model_label.split(":")[0]

    req_id = _req_id(request)
    logger.info(f"[{req_id}] [Gemini] Incoming request for model: '{model_label}'")

    model_obj = _resolve_model(model_label)
    if model_obj is None:
        return JSONResponse(status_code=404, content={
            "error": {
                "code": 404,
                "message": f"Model '{model_label}' is not present in the discovered native G4F catalogue.",
                "status": "NOT_FOUND",
            }
        })

    backend = model_obj["backend"]
    actual_model_id = model_obj["id"]

    if model_obj.get("native"):
        openai_payload = _gemini_to_openai(payload, actual_model_id)
        openai_payload["stream"] = stream
        try:
            result = await create_chat_completion(openai_payload, model_obj)
            if stream:
                completion_id = f"chatcmpl-{uuid.uuid4().hex}"
                created = int(time.time())

                async def native_gemini_stream():
                    try:
                        async for item in result:
                            chunk = normalize_chunk(item, model_label, completion_id, created)
                            gemini_chunk = _openai_chunk_to_gemini_chunk(chunk, completion_id)
                            if gemini_chunk:
                                yield f"data: {json.dumps(gemini_chunk)}\n\n".encode("utf-8")
                        yield b"data: [DONE]\n\n"
                    except Exception as exc:
                        logger.exception("Native G4F Gemini stream failed")
                        error = {"error": {"code": 502, "message": str(exc), "status": "UPSTREAM_ERROR"}}
                        yield f"data: {json.dumps(error)}\n\n".encode("utf-8")

                return StreamingResponse(native_gemini_stream(), media_type="text/event-stream")

            response = normalize_completion(result, model_label)
            return JSONResponse(content=_openai_to_gemini_response(response, model_label))
        except NativeProviderError as exc:
            logger.warning("Native G4F provider resolution failed: %s", exc)
            return JSONResponse(status_code=503, content={"error": {"code": 503, "message": str(exc), "status": "UNAVAILABLE"}})
        except Exception as exc:
            logger.exception("Native G4F Gemini completion failed")
            return JSONResponse(status_code=502, content={"error": {"code": 502, "message": str(exc), "status": "UPSTREAM_ERROR"}})

    if not model_obj.get("native"):
        return JSONResponse(status_code=501, content={
            "error": "Only native, API-less G4F provider/model pairs are supported by this bridge."
        })

@app.post("/v1/chat/completions")
async def chat_completions(request: Request):
    payload = await request.json()
    requested_label = payload.get("model")

    logger.info(f"[{_req_id(request)}] [Chat] Incoming request for model: '{requested_label}'")

    model_obj = _resolve_model(requested_label)
    if model_obj is None:
        logger.warning(f"Rejected: Model '{requested_label}' not recognized.")
        return JSONResponse(status_code=400, content={"error": f"Model '{requested_label}' not recognized."})
    backend = model_obj["backend"]
    actual_model_id = model_obj["id"]

    if model_obj.get("native"):
        payload["model"] = actual_model_id
        payload = _normalize_openai_messages(payload)
        try:
            result = await create_chat_completion(payload, model_obj)
            if payload.get("stream", False):
                completion_id = f"chatcmpl-{uuid.uuid4().hex}"
                created = int(time.time())

                async def native_stream_generator():
                    try:
                        async for item in result:
                            chunk = normalize_chunk(item, requested_label, completion_id, created)
                            yield f"data: {json.dumps(chunk)}\n\n".encode("utf-8")
                        yield b"data: [DONE]\n\n"
                    except Exception as exc:
                        logger.exception("Native G4F stream failed")
                        error = {"error": {"message": str(exc), "type": "server_error"}}
                        yield f"data: {json.dumps(error)}\n\n".encode("utf-8")

                return StreamingResponse(native_stream_generator(), media_type="text/event-stream")

            response = normalize_completion(result, requested_label)
            return JSONResponse(content=response)
        except NativeProviderError as exc:
            logger.warning("Native G4F provider resolution failed: %s", exc)
            return JSONResponse(status_code=503, content={"error": str(exc)})
        except Exception as exc:
            logger.exception("Native G4F completion failed")
            return JSONResponse(status_code=502, content={"error": str(exc)})

    if not model_obj.get("native"):
        return JSONResponse(status_code=501, content={
            "error": "Only native, API-less G4F provider/model pairs are supported by this bridge."
        })

@app.post("/v1/responses")
async def responses(request: Request):
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"error": {"message": "Invalid JSON body", "type": "invalid_request_error"}})

    requested_label = payload.get("model", "")
    model_obj = _resolve_model(requested_label)
    if model_obj is None:
        return JSONResponse(status_code=400, content={
            "error": {"message": f"Model '{requested_label}' not recognized.", "type": "invalid_request_error"}
        })
    if not model_obj.get("native"):
        return JSONResponse(status_code=501, content={
            "error": "Only native, API-less G4F provider/model pairs are supported by this bridge."
        })

    openai_payload = _responses_to_openai(payload)
    openai_payload["model"] = model_obj["id"]
    try:
        result = await create_chat_completion(openai_payload, model_obj)
        if payload.get("stream", False):
            response_id = f"resp_{uuid.uuid4().hex[:24]}"
            completion_id = f"chatcmpl-{uuid.uuid4().hex}"
            created = int(time.time())

            async def native_responses_stream():
                state = {"started": False, "item_added": False}
                try:
                    async for item in result:
                        chunk = normalize_chunk(item, requested_label, completion_id, created)
                        events = _openai_chunk_to_responses_events(chunk, response_id, state)
                        for event in events:
                            yield f"event: {event['type']}\ndata: {json.dumps(event)}\n\n".encode("utf-8")
                    yield b"data: [DONE]\n\n"
                except Exception as exc:
                    logger.exception("Native G4F Responses stream failed")
                    error = {"type": "error", "error": {"type": "api_error", "message": str(exc)}}
                    yield f"event: error\ndata: {json.dumps(error)}\n\n".encode("utf-8")

            return StreamingResponse(native_responses_stream(), media_type="text/event-stream")

        response = normalize_completion(result, requested_label)
        return JSONResponse(content=_openai_to_responses_response(response))
    except NativeProviderError as exc:
        logger.warning("Native G4F provider resolution failed: %s", exc)
        return JSONResponse(status_code=503, content={"error": str(exc)})
    except Exception as exc:
        logger.exception("Native G4F Responses completion failed")
        return JSONResponse(status_code=502, content={"error": str(exc)})


def generate_opencode_config(selected_models=None, do_test=False, top_n=None, targets=None, working_only=False):
    global MODEL_MAP, CLAUDE_MODEL_MAP, ACTIVE_MODELS
    MODEL_MAP.clear()
    CLAUDE_MODEL_MAP.clear()

    pre_test_models = []

    if selected_models is not None:
        for m in selected_models:
            MODEL_MAP[m["label"]] = m
        pre_test_models = selected_models
        all_models = selected_models
    else:
        all_models = get_all_models()
        if not all_models:
            logger.error("No models fetched. Cannot generate config.")
            return
        for m in all_models:
            MODEL_MAP[m["label"]] = m
    CLAUDE_MODEL_MAP.clear()
    seen_short = set()
    for label, m in MODEL_MAP.items():
        short = label.split(":")[-1].split("/")[-1]
        claude_name = f"claude-{short}"
        if claude_name not in seen_short and claude_name != label:
            seen_short.add(claude_name)
            CLAUDE_MODEL_MAP[claude_name] = m
    if top_n is None:
        pre_test_models = all_models
    elif top_n == -1:
        pre_test_models = select_diverse_models(all_models, 15)
        logger.info("Selecting 15 native pairs distributed across providers.")
    else:
        pre_test_models = select_diverse_models(all_models, top_n)
        logger.info("Selecting %d native pairs distributed across providers.", len(pre_test_models))

    final_models = list(pre_test_models)
    if do_test:
        logger.info("\nRunning live tests on selected models...")
        passed_models = []
        for m in pre_test_models:
            if test_model_live(m):
                passed_models.append(m)
        logger.info("%d out of %d selected pairs passed this live-test run.",
                    len(passed_models), len(pre_test_models))
        if working_only:
            final_models = passed_models
            logger.info("Working-only mode: retaining only pairs that passed this run.")
        else:
            logger.info(
                "Keeping all %d selected pairs; live-test failures are diagnostic, "
                "not proof of permanent unavailability. Use --working-only to filter them.",
                len(final_models)
            )

    if not final_models:
        logger.error("No valid models to save. Exiting.")
        sys.exit(1)

    ACTIVE_MODELS.clear()
    for m in final_models:
        ACTIVE_MODELS.add(m["label"])

    logger.info(f"Saving {len(final_models)} models...")

    if targets is None:
        targets = ["opencode"]

    for target in targets:
        if target == "opencode":
            continue
        conflicts = _detect_config_conflicts(target, final_models)
        if conflicts:
            logger.info(f"Conflict detection for {target}:")
            for c in conflicts:
                logger.info(c)

    target_map = {
        "opencode": opencode,
        "claude-code": claude_code,
        "codex": codex,
        "cursor": cursor,
        "antigravity": antigravity,
    }

    for target in targets:
        module = target_map.get(target)
        if module:
            module.write_config(final_models, top_n if target == "opencode" else None)

def cli_main():
    setup_logging()

    parser = argparse.ArgumentParser(
        description="G4F Bridge API-less - local bridge using native G4F Python providers",
        formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--keys", action="store_true",
                        help="Deprecated compatibility flag; no G4F gateway key is used")
    parser.add_argument("-l", "--list", nargs='?', const=-1, default=None, type=int,
                        help="List executable native Python model/provider pairs (optionally limit count)")
    parser.add_argument("--catalog", nargs='?', const=-1, default=None, type=int,
                        help="List the broad G4F metadata catalogue, including JS/core entries (optionally limit count)")
    parser.add_argument("--all", action="store_true",
                        help="Select every discovered native Python model/provider pair (no sampling)")
    parser.add_argument("-m", "--model", type=str, nargs="+",
                        help="Search for models matching terms (e.g. -m gpt deepseek)")
    parser.add_argument("-t", "--test", action="store_true",
                        help="Probe selected models; failures are reported but retained by default")
    parser.add_argument("--working-only", action="store_true",
                        help="With --test, retain only pairs that pass this live-test run")
    parser.add_argument("-b", "--best", nargs='?', const=-1, default=None, type=int,
                        help="Select N native pairs distributed across providers; -t live-tests them")
    parser.add_argument("-s", "--setup", action="store_true",
                        help="Deprecated: native G4F mode does not require a gateway key")
    parser.add_argument("--target", nargs="+", choices=TARGET_CHOICES, default=None,
                        help=f"Target tools (default: all installed tools). Choices: {', '.join(TARGET_CHOICES)}")
    args = parser.parse_args()

    if args.working_only and not args.test:
        parser.error("--working-only requires --test")
    if args.all and args.best is not None:
        parser.error("Use either --all or --best, not both")

    if args.keys:
        logger.info("Native G4F mode does not require a G4F gateway API key.")
        return

    logger.info("Inference uses native G4F Python providers only; remote catalogue endpoints are metadata-only.")

    if args.catalog is not None:
        catalogue = get_catalog_models()
        if not catalogue:
            logger.error("No remote or local catalogue entries could be discovered.")
            sys.exit(1)
        limit = None if args.catalog == -1 else max(0, args.catalog)
        shown = catalogue if limit is None else catalogue[:limit]
        native_count = sum(item["native_python"] for item in catalogue)
        print("\\nG4F catalogue: %d model/provider entries" % len(catalogue))
        print("Native Python candidates: %d" % native_count)
        print("Catalogue-only entries: %d\\n" % (len(catalogue) - native_count))
        for index, item in enumerate(shown, 1):
            status = "NATIVE" if item["native_python"] else "CATALOG"
            print("  %5d. [%-7s] %s  (%s)" % (index, status, item["label"], item["source"]))
        if len(shown) < len(catalogue):
            print("\\n  ... and %d more; use --catalog to show all" % (len(catalogue) - len(shown)))
        print()
        sys.exit(0)

    if args.list is not None:
        all_models = get_all_models()
        if not all_models:
            logger.error("No models available.")
            sys.exit(1)
        limit = None if args.list == -1 else args.list
        if limit is not None and limit < len(all_models):
            print(f"\nFirst {limit} models from the local G4F catalogue:\n")
            models_to_show = all_models[:limit]
        else:
            print(f"\nAll {len(all_models)} models from the local G4F catalogue:\n")
            models_to_show = all_models
        for i, m in enumerate(models_to_show, 1):
            label = m.get("label", m.get("id", "?"))
            print(f"  {i:>3}. {label}")
        print()
        sys.exit(0)

    if args.target is None:
        targets = _detect_installed_targets() or ["opencode"]
    elif "all" in args.target:
        targets = ALL_TARGETS
    else:
        targets = args.target

    if args.setup:
        logger.info("Native G4F mode does not require a gateway-key setup wizard.")
        if not args.model and args.best is None:
            return

    if args.model or args.best is not None or not args.setup:
        if args.model or args.best is not None or args.all:
            logger.info("Running pre-flight checks...")
            _run_preflight_checks(targets)

    if args.model:
        all_models = get_all_models()
        if not all_models:
            sys.exit(1)
        selected = interactive_model_selection(args.model, all_models)
        if not selected:
            logger.warning("No models selected. Exiting.")
            sys.exit(0)
        generate_opencode_config(selected_models=selected, do_test=args.test, targets=targets,
                                 working_only=args.working_only)
    elif args.all:
        logger.info("Selecting every discovered native model/provider pair.")
        generate_opencode_config(top_n=None, do_test=args.test, targets=targets,
                                 working_only=args.working_only)
    elif args.best is not None:
        generate_opencode_config(top_n=args.best, do_test=args.test, targets=targets,
                                 working_only=args.working_only)
    else:
        all_models = get_all_models()
        if not all_models:
            logger.error("No models available from any backend.")
            sys.exit(1)
        print(f"\nAvailable models ({len(all_models)} total):\n")
        for i, m in enumerate(all_models[:30], 1):
            label = m.get("label", m.get("id", "?"))
            print(f"  {i:>3}. {label}")
        if len(all_models) > 30:
            print(f"\n  ... and {len(all_models) - 30} more (use -l to list all)")
        print()

        logger.info(f"Generating config for {len(all_models)} models")
        generate_opencode_config(selected_models=all_models, do_test=False, targets=targets)

    print(f"\nStarting Bridge on http://127.0.0.1:{PORT} ...")
    logger.info(f"Bridge running on http://127.0.0.1:{PORT}")
    logger.info(f"Concurrent request limit: 50")
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")

if __name__ == "__main__":
    cli_main()
