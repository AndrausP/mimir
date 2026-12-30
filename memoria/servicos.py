"""Acorda o que o Mimir precisa: Ollama (vetores) e Docker com o banco mimir-db.

Chamado no inicio da sessao (mimir.py despertar -> rotina) e, sem espera longa, por base.conectar().
Nunca derruba nada: outra sessao pode estar usando.
"""
from __future__ import annotations

import os
import shutil
import socket
import subprocess
import time
from pathlib import Path

MEMORIA = Path(__file__).resolve().parent
RAIZ = MEMORIA.parent
TRAVA = MEMORIA / "despertar.trava"
BANCO = ("127.0.0.1", 5434)
OLLAMA = ("127.0.0.1", 11434)
JANELA = 0x00000008 | 0x00000200 | 0x08000000 if os.name == "nt" else 0  # solto e sem janela
DOCKER_EXE = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Docker/Docker/resources/bin/docker.exe"
OLLAMA_EXE = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/Ollama/ollama.exe"


def porta_aberta(destino: tuple[str, int], timeout: float = 1.0) -> bool:
    try:
        with socket.create_connection(destino, timeout=timeout):
            return True
    except OSError:
        return False


def esperar(destino: tuple[str, int], segundos: float) -> bool:
    fim = time.monotonic() + segundos
    while time.monotonic() < fim:
        if porta_aberta(destino):
            return True
        time.sleep(2)
    return porta_aberta(destino)


def _docker() -> str:
    return shutil.which("docker") or str(DOCKER_EXE)


def _solto(comando: list[str]) -> None:
    subprocess.Popen(comando, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, creationflags=JANELA)


def docker_responde() -> bool:
    try:
        r = subprocess.run([_docker(), "info"], capture_output=True, timeout=30,
                           stdin=subprocess.DEVNULL)
        return r.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _com_trava(corpo, destino: tuple[str, int], espera: float) -> bool:
    """So uma sessao sobe; as outras esperam a porta abrir. Trava velha (>5 min) e ignorada."""
    try:
        if TRAVA.exists() and time.time() - TRAVA.stat().st_mtime > 300:
            TRAVA.unlink(missing_ok=True)
        fd = os.open(TRAVA, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except OSError:
        return esperar(destino, espera)
    try:
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        return corpo()
    finally:
        TRAVA.unlink(missing_ok=True)


def subir_ollama(espera: float = 40) -> bool:
    if porta_aberta(OLLAMA):
        return True
    exe = shutil.which("ollama") or str(OLLAMA_EXE)
    try:
        _solto([exe, "serve"])
    except OSError:
        return False
    return esperar(OLLAMA, espera)


def subir_banco(espera: float = 150) -> bool:
    """Abre o Docker Desktop (se preciso) e o container mimir-db; espera a porta 5434."""
    if porta_aberta(BANCO):
        return True

    def corpo() -> bool:
        if not docker_responde():
            try:
                _solto([_docker(), "desktop", "start", "--detach"])
            except OSError:
                return False
            fim = time.monotonic() + espera
            while time.monotonic() < fim and not docker_responde():
                time.sleep(3)
        try:  # idempotente: cria ou religa o container sem mexer nos dados
            subprocess.run([_docker(), "compose", "-f", str(RAIZ / "docker-compose.yml"), "up", "-d"],
                           capture_output=True, timeout=120, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired):
            pass
        return esperar(BANCO, 60)

    return _com_trava(corpo, BANCO, espera)


def garantir_banco(espera: float = 150) -> None:
    """Para o conectar(): volta na hora se o banco esta de pe; senao sobe e espera."""
    if not subir_banco(espera):
        raise OSError("banco do Mimir fora do ar: o Docker nao subiu a tempo. "
                      "Abra o Docker Desktop e tente de novo.")


def despertar() -> str:
    """Rotina de inicio de sessao: Ollama e banco de pe, com relatorio curto para o log."""
    linhas = []
    for nome, subir in (("Ollama", subir_ollama), ("banco (Docker)", subir_banco)):
        antes = porta_aberta(OLLAMA if nome == "Ollama" else BANCO)
        ok = subir()
        linhas.append(f"{nome}: " + ("ja estava de pe" if antes else "subiu" if ok else "NAO subiu"))
    return "despertar: " + "; ".join(linhas)
