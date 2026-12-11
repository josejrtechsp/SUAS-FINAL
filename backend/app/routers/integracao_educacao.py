# app/routers/integracao_educacao.py
"""
Integração Educação -> Assistência Social (alerta de aluno faltoso ao CRAS).

Duas partes:
1) POST /api/integracoes/educacao/alertas
   Quem chama é o SERVIDOR da Educação (não uma pessoa). Ele prova quem é com a chave
   secreta no cabeçalho X-Chave-Integracao. A chave fica só na variável de ambiente
   SUAS_INTEGRACAO_EDUCACAO_CHAVE (nunca no código). Sem a variável, a rota fica desligada.
   O município é achado pelo código IBGE e precisa estar cadastrado e ativo aqui.
   Se o mesmo encaminhamento chegar de novo, não cria outro: devolve o mesmo protocolo.

2) /cras/educacao/alertas (lista e andamento)
   Para a equipe do CRAS logada. Cada pessoa só vê os alertas do próprio município;
   admin e gestor de consórcio escolhem o município.
"""
from __future__ import annotations

import hmac
import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, func, select

from app.core.auth import get_current_user, normalizar_perfil, pode_acesso_global
from app.core.db import get_session
from app.models.educacao_alerta import EducacaoAlerta, EducacaoAlertaEvento
from app.models.municipio import Municipio
from app.models.usuario import Usuario

router = APIRouter(tags=["integracao_educacao"])

VAR_CHAVE = "SUAS_INTEGRACAO_EDUCACAO_CHAVE"
STATUS_VALIDOS = ("novo", "em_atendimento", "concluido")

# Quem da Assistência Social pode ver os alertas (dados de criança: só equipe técnica e gestão).
PERFIS_EQUIPE = {
    "tecnico", "operador", "coord_municipal", "gestor", "secretario", "gestor_consorcio", "admin",
}


# ------------------------------------------------------------
# Formato do pacote que a Educação envia (contrato em docs/integracao-educacao.md)
# Campos a mais são ignorados e nunca guardados.
# ------------------------------------------------------------
class AlertaEducacaoEntrada(BaseModel):
    model_config = ConfigDict(extra="ignore")

    origem: str = Field(default="educacao", max_length=30)
    municipio_ibge: str = Field(min_length=6, max_length=7)
    encaminhamento_id: int = Field(ge=1)
    aluno_nome: str = Field(min_length=1, max_length=200)
    data_nascimento: Optional[str] = Field(default=None, max_length=10)
    escola: Optional[str] = Field(default=None, max_length=200)
    turma: Optional[str] = Field(default=None, max_length=100)
    motivo: str = Field(min_length=1, max_length=500)
    faltas_seguidas: Optional[int] = Field(default=None, ge=0, le=400)
    percentual_presenca: Optional[float] = Field(default=None, ge=0, le=100)
    responsavel_nome: Optional[str] = Field(default=None, max_length=200)
    responsavel_telefone: Optional[str] = Field(default=None, max_length=40)
    observacao: Optional[str] = Field(default=None, max_length=2000)
    encaminhado_por: Optional[str] = Field(default=None, max_length=200)
    encaminhado_em: Optional[datetime] = None


class MudarStatusEntrada(BaseModel):
    status: str
    nota: Optional[str] = Field(default=None, max_length=2000)


# ------------------------------------------------------------
# Funções de apoio
# ------------------------------------------------------------
def _agora() -> datetime:
    return datetime.now(timezone.utc)  # sempre em UTC


def _protocolo(alerta: EducacaoAlerta) -> str:
    ano = (alerta.recebido_em or _agora()).year
    return f"EDU-{ano}-{int(alerta.id or 0):06d}"


def _conferir_chave(chave_recebida: Optional[str]) -> None:
    chave_certa = (os.getenv(VAR_CHAVE) or "").strip()
    if not chave_certa:
        raise HTTPException(status_code=503, detail="Integração com a Educação desligada neste servidor.")
    if len(chave_certa) < 24:
        raise HTTPException(status_code=503, detail="Chave da integração curta demais; use pelo menos 24 caracteres.")
    if not chave_recebida or not hmac.compare_digest(chave_recebida.strip().encode(), chave_certa.encode()):
        raise HTTPException(status_code=401, detail="Chave de integração inválida.")


def _em_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)  # sem fuso: a Educação manda em UTC
    return dt.astimezone(timezone.utc)


def _limpo(v: Optional[str]) -> Optional[str]:
    if v is None:
        return None
    v = v.strip()
    return v or None


def _evento(session: Session, alerta_id: int, tipo: str, detalhe: Optional[str], por: Optional[str]) -> None:
    session.add(EducacaoAlertaEvento(alerta_id=alerta_id, tipo=tipo, detalhe=detalhe, por_nome=por, em=_agora()))


def _exigir_equipe(usuario: Usuario) -> None:
    if normalizar_perfil(getattr(usuario, "perfil", None)) not in PERFIS_EQUIPE:
        raise HTTPException(status_code=403, detail="Seu perfil não tem acesso aos alertas da Educação.")


def _municipio_do_pedido(usuario: Usuario, municipio_id: Optional[int]) -> int:
    """Município que a pessoa pode ver. Nunca confia no número vindo do navegador, exceto para perfis globais."""
    if pode_acesso_global(usuario):
        if municipio_id:
            return int(municipio_id)
        if usuario.municipio_id:
            return int(usuario.municipio_id)
        raise HTTPException(status_code=400, detail="Escolha o município para ver os alertas.")
    if not usuario.municipio_id:
        raise HTTPException(status_code=403, detail="Seu usuário não está ligado a um município.")
    return int(usuario.municipio_id)


def _para_tela(a: EducacaoAlerta, eventos: Optional[List[EducacaoAlertaEvento]] = None) -> Dict[str, Any]:
    d = a.model_dump()
    d["protocolo"] = _protocolo(a)
    if eventos is not None:
        d["eventos"] = [e.model_dump() for e in eventos]
    return d


# ------------------------------------------------------------
# 1) Recebimento (servidor da Educação -> SUAS)
# ------------------------------------------------------------
@router.post("/api/integracoes/educacao/alertas")
def receber_alerta(
    dados: AlertaEducacaoEntrada,
    response: Response,
    x_chave_integracao: Optional[str] = Header(default=None),
    session: Session = Depends(get_session),
) -> Dict[str, Any]:
    _conferir_chave(x_chave_integracao)

    ibge = dados.municipio_ibge.strip()
    municipio = session.exec(select(Municipio).where(Municipio.codigo_ibge == ibge)).first()
    if not municipio or not municipio.ativo:
        raise HTTPException(
            status_code=422,
            detail=f"Município com código IBGE {ibge} não está cadastrado ou ativo na Assistência Social.",
        )

    origem = (dados.origem or "educacao").strip().lower() or "educacao"

    def _ja_existe() -> Optional[EducacaoAlerta]:
        return session.exec(
            select(EducacaoAlerta).where(
                EducacaoAlerta.municipio_id == municipio.id,
                EducacaoAlerta.origem == origem,
                EducacaoAlerta.encaminhamento_origem_id == dados.encaminhamento_id,
            )
        ).first()

    def _resposta_repetido(existente: EducacaoAlerta) -> Dict[str, Any]:
        _evento(session, existente.id, "reenviado", "A Educação enviou de novo o mesmo encaminhamento.", "Sistema da Educação")
        session.commit()
        response.status_code = 200
        return {"protocolo": _protocolo(existente), "id": existente.id, "repetido": True}

    existente = _ja_existe()
    if existente:
        return _resposta_repetido(existente)

    alerta = EducacaoAlerta(
        municipio_id=int(municipio.id),
        origem=origem,
        encaminhamento_origem_id=dados.encaminhamento_id,
        aluno_nome=dados.aluno_nome.strip(),
        data_nascimento=_limpo(dados.data_nascimento),
        escola=_limpo(dados.escola),
        turma=_limpo(dados.turma),
        motivo=dados.motivo.strip(),
        faltas_seguidas=dados.faltas_seguidas,
        percentual_presenca=dados.percentual_presenca,
        responsavel_nome=_limpo(dados.responsavel_nome),
        responsavel_telefone=_limpo(dados.responsavel_telefone),
        observacao=_limpo(dados.observacao),
        encaminhado_por=_limpo(dados.encaminhado_por),
        encaminhado_em=_em_utc(dados.encaminhado_em),
        status="novo",
        recebido_em=_agora(),
        atualizado_em=_agora(),
    )
    session.add(alerta)
    try:
        session.commit()
    except IntegrityError:
        # Duas entregas do mesmo encaminhamento ao mesmo tempo: a outra gravou primeiro.
        session.rollback()
        existente = _ja_existe()
        if not existente:
            raise
        return _resposta_repetido(existente)
    session.refresh(alerta)
    _evento(session, alerta.id, "recebido", f"Encaminhado por {alerta.encaminhado_por or 'escola'}.", "Sistema da Educação")
    session.commit()

    response.status_code = 201
    return {"protocolo": _protocolo(alerta), "id": alerta.id, "repetido": False}


# ------------------------------------------------------------
# 2) Tela do CRAS
# ------------------------------------------------------------
@router.get("/cras/educacao/alertas")
def listar_alertas(
    status: Optional[str] = Query(default=None),
    municipio_id: Optional[int] = Query(default=None),
    usuario: Usuario = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> Dict[str, Any]:
    _exigir_equipe(usuario)
    mid = _municipio_do_pedido(usuario, municipio_id)

    consulta = select(EducacaoAlerta).where(EducacaoAlerta.municipio_id == mid)
    if status:
        if status not in STATUS_VALIDOS:
            raise HTTPException(status_code=400, detail="Situação inválida. Use novo, em_atendimento ou concluido.")
        consulta = consulta.where(EducacaoAlerta.status == status)
    itens = session.exec(consulta.order_by(EducacaoAlerta.recebido_em.desc())).all()

    contagem = {s: 0 for s in STATUS_VALIDOS}
    for s, n in session.exec(
        select(EducacaoAlerta.status, func.count()).where(EducacaoAlerta.municipio_id == mid).group_by(EducacaoAlerta.status)
    ).all():
        contagem[s] = int(n)

    return {"itens": [_para_tela(a) for a in itens], "contagem": contagem}


def _buscar(session: Session, usuario: Usuario, alerta_id: int) -> EducacaoAlerta:
    alerta = session.get(EducacaoAlerta, alerta_id)
    if not alerta:
        raise HTTPException(status_code=404, detail="Alerta não encontrado.")
    if not pode_acesso_global(usuario) and int(alerta.municipio_id) != int(usuario.municipio_id or 0):
        # Mesmo recado de "não encontrado": não revela que existe em outro município.
        raise HTTPException(status_code=404, detail="Alerta não encontrado.")
    return alerta


@router.get("/cras/educacao/alertas/{alerta_id}")
def ver_alerta(
    alerta_id: int,
    usuario: Usuario = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> Dict[str, Any]:
    _exigir_equipe(usuario)
    alerta = _buscar(session, usuario, alerta_id)
    eventos = session.exec(
        select(EducacaoAlertaEvento)
        .where(EducacaoAlertaEvento.alerta_id == alerta.id)
        .order_by(EducacaoAlertaEvento.em.desc())
    ).all()
    return _para_tela(alerta, eventos)


@router.post("/cras/educacao/alertas/{alerta_id}/status")
def mudar_status(
    alerta_id: int,
    dados: MudarStatusEntrada,
    usuario: Usuario = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> Dict[str, Any]:
    _exigir_equipe(usuario)
    if dados.status not in STATUS_VALIDOS:
        raise HTTPException(status_code=400, detail="Situação inválida. Use novo, em_atendimento ou concluido.")
    alerta = _buscar(session, usuario, alerta_id)

    nota = _limpo(dados.nota)
    mudou = dados.status != alerta.status
    if not mudou and not nota:
        raise HTTPException(status_code=400, detail="Nada mudou: escolha outra situação ou escreva uma anotação.")

    if mudou:
        alerta.status = dados.status
    if nota:
        alerta.nota_cras = nota
    alerta.atualizado_em = _agora()
    alerta.atualizado_por_nome = usuario.nome
    session.add(alerta)
    _evento(session, alerta.id, dados.status if mudou else "nota", nota, usuario.nome)
    session.commit()
    session.refresh(alerta)
    return _para_tela(alerta)
