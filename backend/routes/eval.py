"""Evaluation API."""

import asyncio
import uuid
from typing import Any

from fastapi import APIRouter, BackgroundTasks, HTTPException

router = APIRouter()

# In-memory job store
_jobs: dict[str, dict[str, Any]] = {}


@router.post("/eval/start")
async def start_evaluation(request: dict[str, Any], background_tasks: BackgroundTasks):
    """Start an evaluation job.

    Body: {split: "A", limit: 20}
    """
    job_id = str(uuid.uuid4())[:8]
    _jobs[job_id] = {"status": "pending", "progress": {}, "results": None}

    background_tasks.add_task(
        _run_evaluation, job_id, request.get("split", "A"), request.get("limit")
    )

    return {"job_id": job_id, "status": "pending"}


@router.get("/eval/status/{job_id}")
async def get_eval_status(job_id: str):
    """Get evaluation job status."""
    job = _jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return {
        "job_id": job_id,
        "status": job["status"],
        "progress": job.get("progress", {}),
        "results": job.get("results"),
    }


def _run_evaluation(job_id: str, split: str = "A", limit: int | None = None):
    """Run evaluation in background."""
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

    try:
        _jobs[job_id]["status"] = "running"

        from backend.services.pipeline_service import PipelineService
        from agent.evaluation.local_eval import evaluate_answers_comprehensive
        import json

        service = PipelineService()

        # Load questions
        questions_dir = Path("public_dataset_a/public_dataset_upload/questions")
        if not questions_dir.exists():
            questions_dir = Path("../public_dataset_a/public_dataset_upload/questions")

        # Simple question loading
        all_questions = []
        group_dir = questions_dir / f"group_{split.lower()}"
        if not group_dir.exists():
            group_dir = questions_dir

        for json_path in sorted(group_dir.glob("*_questions.json")):
            with open(json_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            items = data if isinstance(data, list) else data.get("questions", [])
            for q in items:
                q["source_path"] = str(json_path)
                q["split"] = split
                all_questions.append(q)

        if limit:
            all_questions = all_questions[:limit]

        total = len(all_questions)
        results = []
        gold_answers = {}

        for i, q_data in enumerate(all_questions):
            qid = q_data.get("qid", f"Q{i}")
            gold_answers[qid] = q_data.get("answer", q_data.get("gold_answer", ""))

            try:
                result = service.answer_question(q_data)
                results.append(result)
            except Exception as e:
                results.append({"qid": qid, "answer": "A", "mode": "error", "error": str(e)})

            _jobs[job_id]["progress"] = {
                "current": i + 1,
                "total": total,
                "qid": qid,
            }

        # Evaluate
        preds = {r["qid"]: r["answer"] for r in results}
        confidences = {r["qid"]: r.get("confidence", 0.5) for r in results}
        eval_result = evaluate_answers_comprehensive(
            gold_answers, preds, service.total_tokens, confidences=confidences
        )

        _jobs[job_id]["results"] = eval_result
        _jobs[job_id]["status"] = "completed"

    except Exception as e:
        import traceback
        _jobs[job_id]["status"] = "failed"
        _jobs[job_id]["results"] = {"error": str(e), "traceback": traceback.format_exc()}
