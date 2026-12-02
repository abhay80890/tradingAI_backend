from fastapi import APIRouter, Depends, Body, BackgroundTasks
from sqlalchemy.orm import Session
from core.database import get_db, SessionLocal
from core.security import get_current_user
from models.user import User
from models.research import ResearchJob, Report, AgentRun
from models.security import Security
import uuid
import logging
from datetime import datetime
from services.audit_service import log_event
from typing import Optional

logger = logging.getLogger(__name__)

router = APIRouter(prefix='/api/v1/research', tags=['research'])

def _run_research_job_background(job_id_str: str, symbol: str, user_prompt: Optional[str]):
    """Background task that runs the LangGraph multi-agent pipeline and stores results."""
    from agents.graph import research_graph
    db = SessionLocal()
    try:
        job = db.query(ResearchJob).filter(ResearchJob.id == uuid.UUID(job_id_str)).first()
        if not job:
            return
            
        job.status = "in_progress"
        db.commit()

        initial_state = {
            "job_id": job_id_str,
            "symbol": symbol.upper(),
            "user_prompt": user_prompt or "",
            "market_data": None,
            "financial_metrics": None,
            "technical_signals": None,
            "news_sentiment": None,
            "rag_evidence": None,
            "risk_score": None,
            "portfolio_plan": None,
            "final_report": None,
            "errors": [],
            "current_step": "init"
        }

        final_state = research_graph.invoke(initial_state)

        # Persist Final Report
        if final_state.get("final_report"):
            report = Report(
                id=uuid.uuid4(),
                job_id=job.id,
                content=final_state["final_report"],
                version="1.0"
            )
            db.add(report)

        job.status = "completed"
        db.commit()
    except Exception as e:
        logger.error(f"Research job {job_id_str} failed: {e}")
        try:
            job = db.query(ResearchJob).filter(ResearchJob.id == uuid.UUID(job_id_str)).first()
            if job:
                job.status = "failed"
                db.commit()
        except Exception:
            pass
    finally:
        db.close()

@router.post('/', response_model=dict)
def create_research_job(
    background_tasks: BackgroundTasks,
    symbol: str = Body(..., embed=True),
    custom_prompt: Optional[str] = Body(None, embed=True),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Create a new research job and trigger LangGraph execution in the background."""
    sec = db.query(Security).filter(Security.symbol.ilike(symbol)).first()
    if not sec:
        return {"status": "error", "error_code": "NOT_FOUND", "message": f"Security {symbol} not found"}
        
    correlation_id = str(uuid.uuid4())
    job_id = uuid.uuid4()
    
    job = ResearchJob(
        id=job_id,
        user_id=current_user.id,
        security_id=sec.id,
        status="pending",
        correlation_id=correlation_id,
        created_at=datetime.utcnow()
    )
    
    db.add(job)
    db.commit()
    db.refresh(job)
    
    log_event(db, current_user.id, "research_job_create", "ResearchJob", str(job.id))
    
    # Enqueue background execution
    background_tasks.add_task(_run_research_job_background, str(job.id), symbol, custom_prompt)
    
    return {
        "status": "success",
        "data": {"job_id": str(job.id), "correlation_id": correlation_id},
        "message": "Research job created and queued for execution"
    }

@router.get('/{job_id}', response_model=dict)
def get_research_job(job_id: str, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Get research job details."""
    job = db.query(ResearchJob).filter(ResearchJob.id == job_id, ResearchJob.user_id == current_user.id).first()
    
    if not job:
         return {"status": "error", "error_code": "NOT_FOUND", "message": "Research job not found"}
         
    report = db.query(Report).filter(Report.job_id == job.id).first()
    return {
        "status": "success",
        "data": {
            "id": str(job.id),
            "status": job.status,
            "correlation_id": job.correlation_id,
            "created_at": job.created_at.isoformat(),
            "report": report.content if report else None
        },
        "message": "Research job retrieved"
    }

@router.get('/{job_id}/status', response_model=dict)
def get_research_job_status(job_id: str, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Get just the status of a research job."""
    job = db.query(ResearchJob).filter(ResearchJob.id == job_id, ResearchJob.user_id == current_user.id).first()
    
    if not job:
         return {"status": "error", "error_code": "NOT_FOUND", "message": "Research job not found"}
         
    return {
        "status": "success",
        "data": {
            "id": str(job.id),
            "status": job.status
        },
        "message": "Research job status retrieved"
    }
