from datetime import datetime, timedelta
import uuid
import traceback
from config import supabase


# Called by worker to actually send email (this function should call your email provider)
def send_email_now(scheduled_row):
    # scheduled_row is a dict with scheduled_emails row
    contact_id = scheduled_row["contact_id"]
    contact = supabase.table("contacts").select("*").eq("id", contact_id).single().execute().data
    if not contact:
        return False
    # build email content: if campaign step exists, use content; else if sequence node has config.html use that; else use template
    body = ""
    subject = ""
    if scheduled_row.get("campaign_id"):
        # try campaign_steps
        step_id = scheduled_row.get("step_id")
        step = supabase.table("campaign_steps").select("*").eq("id", step_id).single().execute().data
        if step and step.get("html_content"):
            body = step["html_content"]
            subject = step.get("subject") or ""
    if scheduled_row.get("sequence_id") and not body:
        node = supabase.table("sequence_nodes").select("*").eq("id", scheduled_row.get("step_id")).single().execute().data
        if node and node.get("config", {}).get("html_content"):
            body = node["config"]["html_content"]
            subject = node["config"].get("subject","")
    # fallback to campaign template / campaign subject
    if not body and scheduled_row.get("campaign_id"):
        camp = supabase.table("campaigns").select("*").eq("id", scheduled_row["campaign_id"]).single().execute().data
        if camp and camp.get("template_id"):
            tmpl = supabase.table("email_templates").select("*").eq("id", camp["template_id"]).single().execute().data
            body = tmpl.get("html_content") if tmpl else ""
        subject = camp.get("subject") if camp and not subject else subject


    # send via your email provider (Mailgun/Mailjet/Resend)
    # Example: call a sending function send_via_provider(to, subject, body)
    try:
        # send_via_provider(contact["email"], subject, body)
        # log send
        supabase.table("sends_log").insert({
            "agency_id": scheduled_row["agency_id"],
            "contact_id": contact_id,
            "campaign_id": scheduled_row.get("campaign_id"),
            "sequence_id": scheduled_row.get("sequence_id"),
            "step_id": scheduled_row.get("step_id"),
            "sent_at": datetime.utcnow().isoformat()
        }).execute()
        # create delivered event
        supabase.table("email_events").insert({
            "contact_id": contact_id,
            "campaign_id": scheduled_row.get("campaign_id"),
            "sequence_id": scheduled_row.get("sequence_id"),
            "event_type": "delivered",
            "meta": {}
        }).execute()
        # mark scheduled_emails as sent
        supabase.table("scheduled_emails").update({"status":"sent", "attempts": scheduled_row.get("attempts",0), "last_error": None}).eq("id", scheduled_row["id"]).execute()
        return True
    except Exception as e:
        err = str(e)
        supabase.table("scheduled_emails").update({"status":"failed", "attempts": scheduled_row.get("attempts",0)+1, "last_error": err}).eq("id", scheduled_row["id"]).execute()
        return False

