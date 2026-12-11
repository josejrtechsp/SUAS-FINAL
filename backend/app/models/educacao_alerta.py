# app/models/educacao_alerta.py
"""
Alertas que chegam do sistema da Educação (aluno com muitas faltas encaminhado ao CRAS).

O que guarda: só o mínimo que a escola manda para o CRAS localizar a família
(nome, nascimento, escola, turma, motivo, faltas, responsável e telefone, observação,
quem encaminhou). Nada de saúde, documentos ou endereço (LGPD).

Cada alerta pertence a um município (municipio_id) e só a equipe desse município vê.
A tabela de eventos guarda o histórico de quem mexeu e quando (auditoria).
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import Column, Text, UniqueConstraint
from sqlmodel import Field, SQLModel


def _agora_utc() -> datetime:
    return datetime.now(timezone.utc)


class EducacaoAlerta(SQLModel, table=True):
    __tablename__ = "educacao_alerta"
    # O mesmo encaminhamento da Educação nunca vira dois alertas no mesmo município.
    __table_args__ = (
        UniqueConstraint("municipio_id", "origem", "encaminhamento_origem_id", name="uq_educacao_alerta_origem"),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    municipio_id: int = Field(foreign_key="municipio.id", index=True)

    origem: str = Field(default="educacao", index=True)
    encaminhamento_origem_id: int = Field(index=True)  # número do encaminhamento no sistema da Educação

    aluno_nome: str
    data_nascimento: Optional[str] = None  # AAAA-MM-DD
    escola: Optional[str] = None
    turma: Optional[str] = None
    motivo: str = Field(sa_column=Column(Text, nullable=False))
    faltas_seguidas: Optional[int] = None
    percentual_presenca: Optional[float] = None
    responsavel_nome: Optional[str] = None
    responsavel_telefone: Optional[str] = None
    observacao: Optional[str] = Field(default=None, sa_column=Column(Text))
    encaminhado_por: Optional[str] = None
    encaminhado_em: Optional[datetime] = None

    # Andamento no CRAS: novo -> em_atendimento -> concluido
    status: str = Field(default="novo", index=True)
    nota_cras: Optional[str] = Field(default=None, sa_column=Column(Text))
    recebido_em: datetime = Field(default_factory=_agora_utc, index=True)
    atualizado_em: datetime = Field(default_factory=_agora_utc)
    atualizado_por_nome: Optional[str] = None


class EducacaoAlertaEvento(SQLModel, table=True):
    __tablename__ = "educacao_alerta_evento"

    id: Optional[int] = Field(default=None, primary_key=True)
    alerta_id: int = Field(foreign_key="educacao_alerta.id", index=True)
    tipo: str = Field(index=True)  # recebido | reenviado | em_atendimento | concluido | novo | nota
    detalhe: Optional[str] = Field(default=None, sa_column=Column(Text))
    por_nome: Optional[str] = None
    em: datetime = Field(default_factory=_agora_utc, index=True)
