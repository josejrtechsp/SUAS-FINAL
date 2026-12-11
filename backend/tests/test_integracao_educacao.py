"""
Testes da integração Educação -> CRAS.
Provam: chave obrigatória, município pelo IBGE, sem duplicar, cada município só vê o seu,
perfis sem acesso barrados, andamento registrado no histórico. Só dados fictícios (IBGE 99...).
"""
from fastapi.testclient import TestClient
from sqlmodel import select

from app.core.security import criar_token_acesso, hash_senha
from app.main import app
from app.models.municipio import Municipio
from app.models.usuario import Usuario, UsuarioRead
from app.models.educacao_alerta import EducacaoAlertaEvento

CHAVE = "chave-de-teste-ficticia-1234567890"
URL = "/api/integracoes/educacao/alertas"
cliente = TestClient(app)


def _municipio(s, nome, ibge, ativo=True):
    m = s.exec(select(Municipio).where(Municipio.codigo_ibge == ibge)).first()
    if not m:
        m = Municipio(nome=nome, uf="SP", codigo_ibge=ibge, ativo=ativo)
        s.add(m); s.commit(); s.refresh(m)
    return m


def _usuario(s, email, perfil, municipio_id):
    u = s.exec(select(Usuario).where(Usuario.email == email)).first()
    if not u:
        u = Usuario(nome=f"Pessoa {perfil}", email=email, perfil=perfil, municipio_id=municipio_id,
                    senha_hash=hash_senha("senha-ficticia"))
        s.add(u); s.commit(); s.refresh(u)
    token = criar_token_acesso(UsuarioRead(**u.model_dump()))
    return {"Authorization": f"Bearer {token}"}


def _pacote(**extra):
    p = {
        "origem": "educacao", "municipio_ibge": "9900001", "encaminhamento_id": 12,
        "aluno_nome": "Aluno Fictício", "data_nascimento": "2018-03-07",
        "escola": "EMEF Escola Um", "turma": "3º ano B", "motivo": "5 faltas seguidas",
        "faltas_seguidas": 5, "percentual_presenca": 66.7,
        "responsavel_nome": "Responsável Fictício", "responsavel_telefone": "(99) 99999-0000",
        "observacao": "Família mudou de bairro", "encaminhado_por": "Diretora Fictícia",
        "encaminhado_em": "2026-12-10T13:00:00Z",
    }
    p.update(extra)
    return p


def test_sem_chave_ou_chave_errada_recusa(sessao):
    _municipio(sessao, "Cidade Um", "9900001")
    assert cliente.post(URL, json=_pacote()).status_code == 401
    assert cliente.post(URL, json=_pacote(), headers={"X-Chave-Integracao": "errada"}).status_code == 401


def test_integracao_desligada_sem_variavel(sessao, monkeypatch):
    monkeypatch.delenv("SUAS_INTEGRACAO_EDUCACAO_CHAVE")
    r = cliente.post(URL, json=_pacote(), headers={"X-Chave-Integracao": CHAVE})
    assert r.status_code == 503


def test_municipio_desconhecido_ou_inativo_recusa(sessao):
    _municipio(sessao, "Cidade Inativa", "9900009", ativo=False)
    h = {"X-Chave-Integracao": CHAVE}
    assert cliente.post(URL, json=_pacote(municipio_ibge="9900777"), headers=h).status_code == 422
    assert cliente.post(URL, json=_pacote(municipio_ibge="9900009"), headers=h).status_code == 422


def test_recebe_devolve_protocolo_e_nao_duplica(sessao):
    _municipio(sessao, "Cidade Um", "9900001")
    h = {"X-Chave-Integracao": CHAVE}
    r1 = cliente.post(URL, json=_pacote(), headers=h)
    assert r1.status_code == 201
    protocolo = r1.json()["protocolo"]
    assert protocolo.startswith("EDU-")
    r2 = cliente.post(URL, json=_pacote(), headers=h)
    assert r2.status_code == 200
    assert r2.json()["protocolo"] == protocolo and r2.json()["repetido"] is True


def test_campos_extras_nao_sao_guardados(sessao):
    m = _municipio(sessao, "Cidade Um", "9900001")
    h = {"X-Chave-Integracao": CHAVE}
    r = cliente.post(URL, json=_pacote(encaminhamento_id=50, cpf="000.000.000-00", endereco="Rua X"), headers=h)
    assert r.status_code == 201
    tec = _usuario(sessao, "tec1@ficticio.local", "tecnico", m.id)
    item = cliente.get(f"/cras/educacao/alertas/{r.json()['id']}", headers=tec).json()
    assert "cpf" not in item and "endereco" not in item


def test_cada_municipio_so_ve_o_seu(sessao):
    m1 = _municipio(sessao, "Cidade Um", "9900001")
    m2 = _municipio(sessao, "Cidade Dois", "9900002")
    h = {"X-Chave-Integracao": CHAVE}
    id1 = cliente.post(URL, json=_pacote(), headers=h).json()["id"]
    cliente.post(URL, json=_pacote(municipio_ibge="9900002", encaminhamento_id=99, aluno_nome="Outro Aluno"), headers=h)

    tec1 = _usuario(sessao, "tec1@ficticio.local", "tecnico", m1.id)
    tec2 = _usuario(sessao, "tec2@ficticio.local", "tecnico", m2.id)

    lista1 = cliente.get("/cras/educacao/alertas", headers=tec1).json()
    assert [i["aluno_nome"] for i in lista1["itens"]] == ["Aluno Fictício"]
    # pedir outro município pela barra de endereço não adianta
    lista_tentativa = cliente.get(f"/cras/educacao/alertas?municipio_id={m1.id}", headers=tec2).json()
    assert [i["aluno_nome"] for i in lista_tentativa["itens"]] == ["Outro Aluno"]
    assert cliente.get(f"/cras/educacao/alertas/{id1}", headers=tec2).status_code == 404
    assert cliente.post(f"/cras/educacao/alertas/{id1}/status", json={"status": "concluido"}, headers=tec2).status_code == 404


def test_perfis_sem_acesso_e_sem_login(sessao):
    m1 = _municipio(sessao, "Cidade Um", "9900001")
    assert cliente.get("/cras/educacao/alertas").status_code == 401
    for perfil in ("recepcao", "saude", "financeiro"):
        h = _usuario(sessao, f"{perfil}@ficticio.local", perfil, m1.id)
        assert cliente.get("/cras/educacao/alertas", headers=h).status_code == 403


def test_andamento_fica_no_historico(sessao):
    m1 = _municipio(sessao, "Cidade Um", "9900001")
    aid = cliente.post(URL, json=_pacote(), headers={"X-Chave-Integracao": CHAVE}).json()["id"]
    tec = _usuario(sessao, "tec1@ficticio.local", "tecnico", m1.id)

    r = cliente.post(f"/cras/educacao/alertas/{aid}/status",
                     json={"status": "em_atendimento", "nota": "Visita marcada"}, headers=tec)
    assert r.status_code == 200 and r.json()["status"] == "em_atendimento"
    assert cliente.post(f"/cras/educacao/alertas/{aid}/status", json={"status": "xyz"}, headers=tec).status_code == 400

    lista = cliente.get("/cras/educacao/alertas", headers=tec).json()
    assert lista["contagem"]["em_atendimento"] == 1 and lista["contagem"]["novo"] == 0

    tipos = [e.tipo for e in sessao.exec(select(EducacaoAlertaEvento).where(EducacaoAlertaEvento.alerta_id == aid)).all()]
    assert "recebido" in tipos and "em_atendimento" in tipos
    detalhe = cliente.get(f"/cras/educacao/alertas/{aid}", headers=tec).json()
    assert detalhe["eventos"][0]["por_nome"] == "Pessoa tecnico"


def test_entrega_simultanea_nao_da_erro(sessao, monkeypatch):
    """Se outra entrega gravou entre a checagem e a gravação, responde como repetido (não 500)."""
    _municipio(sessao, "Cidade Um", "9900001")
    h = {"X-Chave-Integracao": CHAVE}
    primeiro = cliente.post(URL, json=_pacote(encaminhamento_id=77), headers=h).json()

    from sqlmodel.orm import session as sessao_mod
    original = sessao_mod.Session.exec
    chamadas = {"n": 0}

    def exec_falso(self, consulta, *a, **k):
        texto = str(consulta)
        if "educacao_alerta" in texto and "encaminhamento_origem_id" in texto and chamadas["n"] == 0:
            chamadas["n"] += 1
            class Vazio:
                def first(self_inner):
                    return None
            return Vazio()  # simula: a checagem não viu o alerta que a outra entrega gravou
        return original(self, consulta, *a, **k)

    monkeypatch.setattr(sessao_mod.Session, "exec", exec_falso)
    r = cliente.post(URL, json=_pacote(encaminhamento_id=77), headers=h)
    assert r.status_code == 200
    assert r.json()["protocolo"] == primeiro["protocolo"] and r.json()["repetido"] is True
