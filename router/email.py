from fastapi import APIRouter, Request, Form, Depends
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from datetime import datetime, date
from config import supabase
from dependencies import template_context, require_session_user
from services.mailgun_api import send_email
import uuid
from services.email import enroll_contact_in_sequence
from starlette.middleware.sessions import SessionMiddleware
from fastapi import HTTPException


router = APIRouter(prefix="/email", tags=["email"])

# campaigns list (main dashboard)
@router.get("/campaigns")
async def campaigns(user=Depends(require_session_user)):

    campaigns = supabase.table("campaigns") \
        .select("*") \
        .eq("agency_id", user["id"]) \
        .order("created_at", desc=True) \
        .execute()

    total_campaigns = len(campaigns.data)

    sent_today = supabase.table("email_events") \
        .select("id") \
        .eq("id", user["id"]) \
        .eq("status", "sent") \
        .gte("created_at", date.today().isoformat()) \
        .execute()

    open_events = supabase.table("email_events") \
        .select("id") \
        .eq("id",  user["id"]) \
        .eq("status", "open") \
        .execute()

    avg_open_rate = (
        round(len(open_events.data) / total_campaigns * 100, 1)
        if total_campaigns else 0
    )

    return {
        "campaigns": campaigns.data,
        "stats": {
            "total_campaigns": total_campaigns,
            "sent_today": len(sent_today.data),
            "avg_open_rate": avg_open_rate
        }
    }

# create campaign page
@router.get("/create_campaigns", response_class=HTMLResponse)
async def create_campaign(request: Request, user=Depends(require_session_user)):
    user_id = user["id"]
    segments = (
        supabase
        .table("segments")
        .select("*")
        .eq("agency_id", user["agency_id"])
        .execute()
        .data or []
    )

    return templates.TemplateResponse(
        "email/create_campaigns.html",
        {
            "request" : request,
            "segments": segments,
            "estimated_reach": 0,
        }
    )

@router.post("/create_campaigns")
async def create_campaign(request: Request, user=Depends(require_session_user)):
    data = await request.json()
    agency_id = user["agency_id"]

    campaign = supabase.table("campaigns").insert({
        "agency_id": agency_id,
        "name": data["name"],
        "subject": data.get("subject", ""),
        "from_email": data.get("from_email", ""),
        "from_name": data.get("from_name", ""),
        "content": data.get("content", ""),
        "status": "draft",
        "created_at": datetime.utcnow().isoformat(),
    }).execute()

    return campaign.data[0]

@router.get("/campaigns/{campaign_id}")
async def get_campaign(campaign_id: str, user=Depends(require_session_user)):
    campaign = supabase.table("campaigns") \
        .select("*") \
        .eq("id", campaign_id) \
        .eq("agency_id", user["agency_id"]) \
        .single() \
        .execute()
    return campaign.data


@router.patch("/campaigns/{campaign_id}")
async def update_campaign(
    campaign_id: str,
    request: Request,
    user=Depends(require_session_user)
):
    data = await request.json()

    campaign = supabase.table("campaigns") \
        .update(data) \
        .eq("id", campaign_id) \
        .eq("agency_id", user["agency_id"]) \
        .execute()

    return campaign.data[0]

@router.post("/send-test")
async def send_test_email(request: Request, user=Depends(require_session_user)):
    data = await request.json()
    campaign_id = data["campaign_id"]
    test_email = data["test_email"]

    campaign = supabase.table("campaigns") \
        .select("*") \
        .eq("id", campaign_id) \
        .single() \
        .execute()

    send_email_task.delay(test_email, campaign.data["subject"], campaign.data["body"])

    return {"status": "sent"}

@router.post("/campaigns/{campaign_id}/send")
async def send_campaign(
    campaign_id: str,
    request: Request,
    user=Depends(require_session_user)
):
    data = await request.json()
    segment_id = data["segment_id"]

    # Get all contacts in segment
    contacts = supabase.table("segment_contacts") \
        .select("contact_id") \
        .eq("segment_id", segment_id) \
        .execute()

    campaign = supabase.table("campaigns") \
        .select("*") \
        .eq("id", campaign_id) \
        .single() \
        .execute()

    # Queue emails for each contact
    for contact in contacts.data:
        send_campaign_email.delay(campaign_id, contact["contact_id"])

    # Update campaign status
    supabase.table("campaigns") \
        .update({"status": "sent"}) \
        .eq("id", campaign_id) \
        .execute()

    return {"status": "queued", "contacts": len(contacts.data)}

@router.delete("/campaigns/{campaign_id}")
async def delete_campaign(campaign_id: str, user=Depends(require_session_user)):
    result = supabase.table("campaigns") \
        .delete() \
        .eq("id", campaign_id) \
        .eq("agency_id", user["agency_id"]) \
        .execute()

    return {"message": "Campaign deleted"}
