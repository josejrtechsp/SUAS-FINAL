"""
Preparação dos testes: banco SQLite temporário (só dados fictícios) e chave de teste.
Roda com: cd backend && python -m pytest
"""
import os
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

# Sempre um banco só de teste: nunca usa o banco de verdade, mesmo se a variável estiver definida.
os.environ["POPRUA_DATABASE_URL"] = "sqlite:///" + str(BACKEND / ".pytest_suas.db")
os.environ["SUAS_INTEGRACAO_EDUCACAO_CHAVE"] = "chave-de-teste-ficticia-1234567890"


@pytest.fixture()
def sessao():
    from sqlmodel import Session, SQLModel
    from app.core.db import engine, init_db

    init_db()
    with Session(engine) as s:
        yield s
    # limpa só as tabelas desta integração entre um teste e outro
    from app.models.educacao_alerta import EducacaoAlerta, EducacaoAlertaEvento
    with Session(engine) as s:
        for m in (EducacaoAlertaEvento, EducacaoAlerta):
            for linha in s.exec(__import__("sqlmodel").select(m)).all():
                s.delete(linha)
        s.commit()


def pytest_sessionfinish(session, exitstatus):
    try:
        (BACKEND / ".pytest_suas.db").unlink()
    except FileNotFoundError:
        pass
