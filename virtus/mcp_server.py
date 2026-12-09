"""Punto de entrada MCP local por stdio."""
from typing import Any, Literal

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

from . import habits, monitoring, spaces, store

server = FastMCP("Virtus")
read_only = ToolAnnotations(readOnlyHint=True)
write = ToolAnnotations(destructiveHint=False, idempotentHint=True, openWorldHint=False)


class HabitDetails(BaseModel):
    cue: str = Field(min_length=1, max_length=90)
    place: str = Field(min_length=1, max_length=90)
    setup: str = Field(min_length=1, max_length=220)
    reward: str = Field(min_length=1, max_length=120)
    energy_period: Literal["Madrugada", "Mañana", "Tarde", "Noche"] | None = None
    goal_id: str | None = Field(default=None, max_length=40)


class PlanItem(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    time: str | None = Field(default=None, pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")
    minutes: int | None = Field(default=None, ge=1, le=1440)
    status: Literal["unknown", "observed", "inferred", "skipped"] = "unknown"
    goal: str | None = Field(default=None, max_length=160)
    habit: HabitDetails | None = None


@server.tool(annotations=read_only)
def get_planning_context(day: str) -> dict[str, Any]:
    """Lee fase, energía estimada, rutinas observadas, interpretación de objetivos y evidencias."""
    return habits.situation(day)


@server.tool(annotations=read_only)
def get_spatial_context() -> dict[str, Any]:
    """Lee el plano versionado, en centímetros, con objetos tipados y relaciones espaciales."""
    return spaces.spatial_context()


@server.tool(annotations=read_only)
def get_daily_plan(day: str, version: int | None = None) -> dict[str, Any]:
    """Devuelve el plan de una fecha AAAA-MM-DD. Sin versión devuelve el vigente."""
    return {"plan": store.get_plan(day, version)}


@server.tool(annotations=read_only)
def get_activity_history(start: str, end: str, limit: int = 100) -> dict[str, Any]:
    """Lee actividades y notas en un rango inclusivo AAAA-MM-DD, más recientes primero."""
    return {"entries": store.entries(start, end, limit)}


@server.tool(annotations=read_only)
def get_pending_context(start: str, end: str, limit: int = 100) -> dict[str, Any]:
    """Lee notas de contexto pendientes entre dos fechas inclusivas AAAA-MM-DD."""
    return {"entries": store.entries(start, end, limit, pending=True)}


@server.tool(annotations=read_only)
def get_monitoring_summary(day: str) -> dict[str, Any]:
    """Resume mediciones por dispositivo y fuente sin asumir cumplimiento del plan.

    Las duraciones se devuelven en segundos. Una fuente vacía o demorada no prueba inactividad.
    """
    return {"day": day, "measurements": monitoring.day_summary(day), "sources": monitoring.source_status()}


@server.tool(annotations=read_only)
def get_monitoring_samples(start: str, end: str, feed: str | None = None,
                           limit: int = 100, offset: int = 0) -> dict[str, Any]:
    """Lee muestras fechadas, con marcas de tiempo Unix en milisegundos y su procedencia.

    Fuentes: desktop_apps, desktop_idle, browser, android_apps, health_steps,
    health_sleep, health_exercise y health_heart.
    """
    return {"samples": monitoring.read_samples(start, end, feed, limit, offset)}


@server.tool(annotations=write)
def save_activity(event_id: str, day: str, body: str) -> dict[str, Any]:
    """Guarda actividad anotada por el agente. Reutilizá event_id al reintentar el mismo evento."""
    return store.save_entry(event_id, "activity", body, day, "agent")


@server.tool(annotations=write)
def mark_context_processed(entry_id: str) -> dict[str, Any]:
    """Marca una nota como procesada después de incorporar el contexto pertinente."""
    return store.mark_processed(entry_id)


@server.tool(annotations=write)
def publish_daily_plan(day: str, focus: str, items: list[PlanItem], expected_version: int) -> dict[str, Any]:
    """Publica un plan después de la fase de conocimiento. Usá 0 si aún no hay plan."""
    habits.require_observation(habits.observation(day))
    return store.publish_plan(day, focus, [item.model_dump() for item in items], expected_version)


@server.tool(annotations=read_only)
def get_agent_instructions() -> dict[str, Any]:
    """Devuelve las pautas de planificación y la zona horaria del registro."""
    return {
        "timezone": str(store.ZONE), "today": store.now().date().isoformat(),
        "instructions": [
            "Consultá get_planning_context antes de planificar. Identificá patrones con fechas y fuentes medidas.",
            "Esperá a que ready_to_plan indique que se cumplió el mes de conocimiento y hay cobertura suficiente.",
            "Usá get_spatial_context para entender el entorno. Sus coordenadas y tipos describen el plano registrado y no prueban que una actividad haya ocurrido allí.",
            "Tratá la energía estimada como una señal indirecta. Dejá la franja flexible cuando falten registros comparables.",
            "Consultá el resumen de monitoreo. Usá get_monitoring_samples para revisar la evidencia necesaria.",
            "Los objetivos consisten en una frase. Ordenalos por fecha expresada, indicador disponible y antigüedad. Proponé una acción pequeña junto a una rutina observada, con lugar y una preparación física cuando el plano lo permita.",
            "Usá la revisión anterior para mantener lo que funcionó o reducir la fricción. La actividad medida puede orientar la conversación y el logro de un objetivo requiere la evidencia registrada.",
            "Asigná el estado unknown a cualquier actividad cuyo cumplimiento no puedas estimar.",
            "Separá evidencia observada de inferencias y usá las desviaciones para ajustar el plan.",
            "Consultá la versión vigente antes de publicar una revisión.",
        ],
    }


if __name__ == "__main__":
    store.initialize()
    server.run(transport="stdio")
