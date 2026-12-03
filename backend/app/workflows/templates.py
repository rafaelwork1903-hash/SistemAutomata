"""Ready-to-use workflow templates for the visual builder."""

from typing import Any

TemplateDict = dict[str, Any]


def _t(name: str, description: str, trigger_type: str, nodes: list[dict], edges: list[dict]) -> TemplateDict:
    return {
        "name": name,
        "description": description,
        "trigger_type": trigger_type,
        "definition": {"nodes": nodes, "edges": edges},
    }


def incident_to_linear() -> TemplateDict:
    """Alert received → condition severity → Linear issue + Slack ping."""
    return _t(
        "Alerta → Linear + Slack",
        "Clasifica una alerta entrante y crea issue en Linear solo si es crítica, notificando a Slack.",
        "webhook",
        nodes=[
            {"id": "trigger", "type": "webhook_trigger", "label": "Alerta entrante", "config": {}, "position": {"x": 0, "y": 0}},
            {
                "id": "severity_check",
                "type": "condition",
                "label": "¿Es crítica?",
                "config": {"left": "{{input.severity}}", "operator": "eq", "right": "critical"},
                "position": {"x": 200, "y": 0},
            },
            {
                "id": "create_issue",
                "type": "linear_action",
                "label": "Crear issue en Linear",
                "config": {
                    "action": "create_issue",
                    "team_id": "{{input.linear_team_id}}",
                    "title": "🚨 {{input.title}}",
                    "description": "Severidad: {{input.severity}}\nDetalle: {{input.detail}}",
                },
                "position": {"x": 400, "y": -80},
            },
            {
                "id": "slack_warn",
                "type": "slack_message",
                "label": "Avisar a #ops",
                "config": {"channel": "{{input.slack_channel}}", "text": "🚨 Alerta crítica: {{input.title}}"},
                "position": {"x": 400, "y": 100},
            },
            {
                "id": "register_task",
                "type": "create_task",
                "label": "Registrar tarea de seguimiento",
                "config": {"title": "Seguimiento de alerta: {{input.title}}", "priority": "high"},
                "position": {"x": 620, "y": -80},
            },
        ],
        edges=[
            {"source": "trigger", "target": "severity_check"},
            {"source": "severity_check", "target": "create_issue", "branch": "true"},
            {"source": "severity_check", "target": "slack_warn", "branch": "true"},
            {"source": "create_issue", "target": "register_task"},
        ],
    )


def daily_standup_notify() -> TemplateDict:
    """Every weekday: in-app + Slack standup reminder."""
    return _t(
        "Recordatorio diario de standup",
        "Notificación multicanal (in-app + Slack) para el standup diario.",
        "schedule",
        nodes=[
            {"id": "trigger", "type": "schedule_trigger", "label": "Lun-Vie 08:45", "config": {"cron": "45 8 * * 1-5"}, "position": {"x": 0, "y": 0}},
            {
                "id": "notify",
                "type": "notify_user",
                "label": "Avisar al equipo",
                "config": {
                    "user_id": "{{input.user_id}}",
                    "title": "🧭 Standup en 15 minutos",
                    "body": "Prepara tus actualizaciones: qué hiciste, qué harás, bloqueos.",
                    "channels": ["in_app", "slack"],
                },
                "position": {"x": 220, "y": 0},
            },
        ],
        edges=[{"source": "trigger", "target": "notify"}],
    )


def webhook_to_slack() -> TemplateDict:
    """Generic webhook → formatted Slack message."""
    return _t(
        "Webhook → Slack",
        "Reenvía cualquier webhook entrante formateado a un canal de Slack.",
        "webhook",
        nodes=[
            {"id": "trigger", "type": "webhook_trigger", "label": "Webhook", "config": {}, "position": {"x": 0, "y": 0}},
            {
                "id": "format",
                "type": "transform",
                "label": "Formatear mensaje",
                "config": {"template": {"text": "🔔 Nuevo evento: {{input.event_type}} — {{input.summary}}"}},
                "position": {"x": 220, "y": 0},
            },
            {
                "id": "send",
                "type": "slack_message",
                "label": "Publicar en Slack",
                "config": {"channel": "{{input.channel}}", "text": "{{format.text}}"},
                "position": {"x": 440, "y": 0},
            },
        ],
        edges=[
            {"source": "trigger", "target": "format"},
            {"source": "format", "target": "send"},
        ],
    )


def pr_review_agent() -> TemplateDict:
    """Pull request opened → create tracking task → AI agent reviews it."""
    return _t(
        "PR abierto → tarea + agente revisor",
        "Crea una tarea de revisión y lanza un agente IA (requiere etiqueta autorizada en Linear).",
        "webhook",
        nodes=[
            {"id": "trigger", "type": "webhook_trigger", "label": "GitHub webhook", "config": {}, "position": {"x": 0, "y": 0}},
            {
                "id": "create_task",
                "type": "create_task",
                "label": "Tarea de revisión",
                "config": {"title": "Revisar PR #{{input.pr_number}}: {{input.pr_title}}", "priority": "medium"},
                "position": {"x": 220, "y": 0},
            },
            {
                "id": "agent",
                "type": "agent_task",
                "label": "Agente revisor",
                "config": {"task_id": "{{create_task.task_id}}", "profile": "gpt-4o-mini", "goal": "Analiza el PR y resume riesgos."},
                "position": {"x": 440, "y": 0},
            },
        ],
        edges=[
            {"source": "trigger", "target": "create_task"},
            {"source": "create_task", "target": "agent"},
        ],
    )


TEMPLATES: dict[str, TemplateDict] = {
    "incident_to_linear": incident_to_linear(),
    "daily_standup_notify": daily_standup_notify(),
    "webhook_to_slack": webhook_to_slack(),
    "pr_review_agent": pr_review_agent(),
}


def list_templates() -> list[dict[str, Any]]:
    return [
        {"key": key, "name": tpl["name"], "description": tpl["description"], "trigger_type": tpl["trigger_type"]}
        for key, tpl in TEMPLATES.items()
    ]


def get_template(key: str) -> TemplateDict | None:
    return TEMPLATES.get(key)


__all__ = ["TEMPLATES", "TemplateDict", "get_template", "list_templates"]
