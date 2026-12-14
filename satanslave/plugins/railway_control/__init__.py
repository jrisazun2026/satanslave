"""Owner-only Railway deployment and status controls for SatanSlave."""
from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from html import escape

import httpx
from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message, CallbackQuery

from satanslave.plugins.access import owner_ids

log = logging.getLogger(__name__)
RAILWAY_API = "https://backboard.railway.com/graphql/v2"


def _config() -> dict[str, str]:
    return {
        "token": os.getenv("RAILWAY_TOKEN", "").strip(),
        "project": os.getenv("RAILWAY_PROJECT_ID", "").strip(),
        "service": os.getenv("RAILWAY_SERVICE_ID", "").strip(),
        "environment": os.getenv("RAILWAY_ENVIRONMENT_ID", "").strip(),
        "workspace": os.getenv("RAILWAY_WORKSPACE_ID", "").strip(),
        "repo": os.getenv("RAILWAY_GITHUB_REPO", "jrisazun2026/satanslave").strip(),
        "branch": os.getenv("RAILWAY_GITHUB_BRANCH", "main").strip() or "main",
        "trial_end": os.getenv("RAILWAY_TRIAL_ENDS_AT", "").strip(),
    }


def _is_owner(user_id: int | None) -> bool:
    return user_id is not None and user_id in owner_ids()


async def _graphql(token: str, query: str, variables: dict | None = None) -> dict:
    async with httpx.AsyncClient(timeout=25) as client:
        response = await client.post(
            RAILWAY_API,
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            json={"query": query, "variables": variables or {}},
        )
        response.raise_for_status()
        payload = response.json()
    if payload.get("errors"):
        messages = "; ".join(str(item.get("message", "Railway API error")) for item in payload["errors"])
        raise RuntimeError(messages[:700])
    return payload.get("data") or {}


async def _latest_commit(repo: str, branch: str) -> str:
    url = f"https://api.github.com/repos/{repo}/commits/{branch}"
    async with httpx.AsyncClient(timeout=20, headers={"Accept": "application/vnd.github+json"}) as client:
        response = await client.get(url)
        response.raise_for_status()
        data = response.json()
    sha = str(data.get("sha", ""))
    if len(sha) != 40:
        raise RuntimeError("GitHub did not return a valid commit SHA.")
    return sha


def _missing(config: dict[str, str]) -> list[str]:
    required = ("token", "project", "service", "environment")
    return [key for key in required if not config[key]]


def register_railway_control() -> Router:
    router = Router(name="railway_control")

    @router.message(Command("deploy"))
    async def deploy(message: Message) -> None:
        if not _is_owner(message.from_user.id if message.from_user else None):
            await message.reply("⛔ ഈ command Owner-ന് മാത്രം.")
            return
        cfg = _config()
        missing = _missing(cfg)
        if missing:
            await message.reply(
                "⚙️ Railway Control configure ചെയ്തിട്ടില്ല. Railway Variables-ൽ ഇവ ചേർക്കുക:\n"
                "<code>RAILWAY_TOKEN</code>, <code>RAILWAY_PROJECT_ID</code>, "
                "<code>RAILWAY_SERVICE_ID</code>, <code>RAILWAY_ENVIRONMENT_ID</code>."
            )
            return
        keyboard = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="✅ Deploy latest main", callback_data="railway:deploy:confirm"),
            InlineKeyboardButton(text="Cancel", callback_data="railway:deploy:cancel"),
        ]])
        await message.reply(
            "🚀 <b>RAILWAY DEPLOY CONFIRMATION</b>\n\n"
            f"Repository: <code>{escape(cfg['repo'])}</code>\n"
            f"Branch: <code>{escape(cfg['branch'])}</code>\n"
            f"Project: <code>{escape(cfg['project'])}</code>\n"
            f"Service: <code>{escape(cfg['service'])}</code>\n\n"
            "Latest commit build ചെയ്ത് deploy ചെയ്യട്ടേ?",
            reply_markup=keyboard,
        )

    @router.callback_query(F.data.startswith("railway:deploy:"))
    async def deploy_callback(callback: CallbackQuery) -> None:
        if not _is_owner(callback.from_user.id):
            await callback.answer("Owner only.", show_alert=True)
            return
        action = (callback.data or "").rsplit(":", 1)[-1]
        if action == "cancel":
            await callback.message.edit_text("❎ Deployment cancelled.")
            await callback.answer()
            return
        cfg = _config()
        missing = _missing(cfg)
        if missing:
            await callback.answer("Railway configuration missing.", show_alert=True)
            return
        await callback.answer("Fetching latest GitHub commit…")
        try:
            sha = await _latest_commit(cfg["repo"], cfg["branch"])
            query = """
                mutation DeployLatest($serviceId: String!, $environmentId: String!, $commitSha: String!) {
                  serviceInstanceDeployV2(serviceId: $serviceId, environmentId: $environmentId, commitSha: $commitSha)
                }
            """
            data = await _graphql(cfg["token"], query, {
                "serviceId": cfg["service"],
                "environmentId": cfg["environment"],
                "commitSha": sha,
            })
            deployment_id = data.get("serviceInstanceDeployV2")
            if not deployment_id:
                raise RuntimeError("Railway did not return a deployment ID.")
            await callback.message.edit_text(
                "✅ <b>Deployment triggered!</b>\n"
                f"Repository: <code>{escape(cfg['repo'])}</code>\n"
                f"Commit: <code>{sha[:12]}</code>\n"
                f"Deployment ID: <code>{escape(str(deployment_id))}</code>\n\n"
                "Build/deploy progress അറിയാൻ /railwaystatus ഉപയോഗിക്കുക."
            )
        except Exception as exc:
            log.exception("Railway deployment trigger failed")
            await callback.message.edit_text(f"❌ Deployment ആരംഭിക്കാനായില്ല:\n<code>{escape(str(exc)[:700])}</code>")

    @router.message(Command("railwaystatus"))
    async def railway_status(message: Message) -> None:
        if not _is_owner(message.from_user.id if message.from_user else None):
            await message.reply("⛔ ഈ command Owner-ന് മാത്രം.")
            return
        cfg = _config()
        missing = _missing(cfg)
        if missing:
            await message.reply("Railway IDs/token configure ചെയ്തിട്ടില്ല. /deploy ഉപയോഗിക്കുന്നതിന് മുമ്പ് Railway Variables ചേർക്കുക.")
            return
        query = """
          query ProjectStatus($projectId: String!, $serviceId: String!, $environmentId: String!) {
            project(id: $projectId) { id name }
            serviceInstance(serviceId: $serviceId, environmentId: $environmentId) {
              id serviceName latestDeployment { id status createdAt }
            }
          }
        """
        try:
            data = await _graphql(cfg["token"], query, {
                "projectId": cfg["project"], "serviceId": cfg["service"], "environmentId": cfg["environment"]
            })
            project = data.get("project") or {}
            service = data.get("serviceInstance") or {}
            latest = service.get("latestDeployment") or {}
            created = latest.get("createdAt", "Unknown")
            await message.reply(
                "🚆 <b>RAILWAY STATUS</b>\n"
                f"Project: <b>{escape(project.get('name', 'Unknown'))}</b>\n"
                f"Service: <b>{escape(service.get('serviceName', 'Unknown'))}</b>\n"
                f"Latest deployment: <b>{escape(latest.get('status', 'No deployment'))}</b>\n"
                f"Created: <code>{escape(str(created))}</code>\n"
                f"Deployment ID: <code>{escape(str(latest.get('id', '—')))}</code>"
            )
        except Exception as exc:
            log.exception("Railway status lookup failed")
            await message.reply(f"❌ Railway status ലഭിച്ചില്ല:\n<code>{escape(str(exc)[:700])}</code>")

    @router.message(Command("railway"))
    async def railway_usage(message: Message) -> None:
        if not _is_owner(message.from_user.id if message.from_user else None):
            await message.reply("⛔ ഈ command Owner-ന് മാത്രം.")
            return
        cfg = _config()
        if not cfg["token"] or not cfg["workspace"]:
            await message.reply(
                "⚙️ Usage/billing വിവരങ്ങൾക്ക് <code>RAILWAY_TOKEN</code>, "
                "<code>RAILWAY_WORKSPACE_ID</code> വേണം.\n"
                "ശ്രദ്ധിക്കുക: Railway public API എല്ലാ അക്കൗണ്ടുകളിലും trial expiry/remaining trial days നൽകണമെന്നില്ല."
            )
            return
        # Workspace identity is verified without guessing undocumented billing fields.
        query = "query WorkspaceInfo($workspaceId: String!) { workspace(workspaceId: $workspaceId) { id name } }"
        try:
            data = await _graphql(cfg["token"], query, {"workspaceId": cfg["workspace"]})
            workspace = data.get("workspace") or {}
            trial_line = "Trial end date: Not configured"
            if cfg["trial_end"]:
                try:
                    end = datetime.fromisoformat(cfg["trial_end"].replace("Z", "+00:00"))
                    if end.tzinfo is None:
                        end = end.replace(tzinfo=timezone.utc)
                    remaining = end - datetime.now(timezone.utc)
                    days = max(0, remaining.days)
                    trial_line = f"Trial remaining: {days} days (ends {end.strftime('%Y-%m-%d %H:%M UTC')})"
                except ValueError:
                    trial_line = "Trial end date: Invalid RAILWAY_TRIAL_ENDS_AT value"
            await message.reply(
                "💳 <b>RAILWAY ACCOUNT</b>\n"
                f"Workspace: <b>{escape(workspace.get('name', 'Unknown'))}</b>\n"
                f"Workspace ID: <code>{escape(workspace.get('id', cfg['workspace']))}</code>\\n"
                f"{escape(trial_line)}\\n\\n"
                "Credits are not exposed by this workspace query. Set RAILWAY_TRIAL_ENDS_AT to the exact ISO timestamp shown in Railway Billing for a countdown.\\n"
                "Use /railwaystatus for service deployment status."
            )
        except Exception as exc:
            log.exception("Railway workspace lookup failed")
            await message.reply(f"❌ Railway account വിവരങ്ങൾ ലഭിച്ചില്ല:\n<code>{escape(str(exc)[:700])}</code>")

    return router
