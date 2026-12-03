"""Tareas largas (descargas) que corren en segundo plano e informan su progreso."""
from __future__ import annotations

import threading
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.db.modelos import ahora_utc


@dataclass
class Tarea:
    id: str
    tipo: str
    total: int = 0
    hechos: int = 0
    estado: str = "pendiente"          # pendiente, corriendo, completada, fallida
    actual: str | None = None          # qué está haciendo ahora
    error: str | None = None
    resultado: dict[str, Any] = field(default_factory=dict)
    creada_en: datetime = field(default_factory=ahora_utc)
    terminada_en: datetime | None = None

    @property
    def progreso(self) -> float:
        return self.hechos / self.total if self.total else 0.0

    def avanzar(self, actual: str | None = None) -> None:
        self.hechos += 1
        self.actual = actual


class Tareas:
    """Registro en memoria. Las tareas se pierden al reiniciar el backend."""

    def __init__(self, hilos: int = 2):
        self._tareas: dict[str, Tarea] = {}
        self._eventos: dict[str, threading.Event] = {}
        self._hilos = ThreadPoolExecutor(max_workers=hilos, thread_name_prefix="tarea")

    def lanzar(self, tipo: str, total: int, trabajo: Callable[[Tarea], dict]) -> Tarea:
        tarea = Tarea(str(uuid.uuid4()), tipo, total)
        self._tareas[tarea.id] = tarea
        self._eventos[tarea.id] = threading.Event()
        self._hilos.submit(self._correr, tarea, trabajo)
        return tarea

    def _correr(self, tarea: Tarea, trabajo: Callable[[Tarea], dict]) -> None:
        tarea.estado = "corriendo"
        try:
            tarea.resultado = trabajo(tarea) or {}
            tarea.estado = "completada"
        except Exception as error:      # noqa: BLE001  se informa en la tarea
            tarea.estado, tarea.error = "fallida", str(error)
        finally:
            tarea.actual, tarea.terminada_en = None, ahora_utc()
            self._eventos[tarea.id].set()

    def obtener(self, id_: str) -> Tarea | None:
        return self._tareas.get(id_)

    def listar(self) -> list[Tarea]:
        return sorted(self._tareas.values(), key=lambda t: t.creada_en, reverse=True)

    def esperar(self, id_: str, timeout: float | None = None) -> Tarea:
        self._eventos[id_].wait(timeout)
        return self._tareas[id_]

    def cerrar(self) -> None:
        self._hilos.shutdown(wait=True, cancel_futures=True)
