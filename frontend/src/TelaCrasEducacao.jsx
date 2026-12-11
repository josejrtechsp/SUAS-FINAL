// TelaCrasEducacao.jsx
// Tela "Alertas da Educação": alunos com muitas faltas que a escola encaminhou ao CRAS.
// O alerta chega sozinho do sistema da Educação. A equipe vê, liga para o responsável,
// marca "Em atendimento" ou "Concluído" e deixa uma anotação. Tudo fica no histórico.
// Só aparecem alertas do município de quem está logado (o servidor garante isso).
import React, { useEffect, useMemo, useState } from "react";
import "./cras_educacao.css";

const SITUACOES = {
  novo: { rotulo: "Novo", classe: "is-novo" },
  em_atendimento: { rotulo: "Em atendimento", classe: "is-andamento" },
  concluido: { rotulo: "Concluído", classe: "is-concluido" },
};

const EVENTOS = {
  recebido: "Recebido da Educação",
  reenviado: "Reenviado pela escola",
  novo: "Voltou para Novo",
  em_atendimento: "Em atendimento",
  concluido: "Concluído",
  nota: "Anotação",
};

// Datas chegam em UTC; mostramos no horário de Brasília, dd/mm/aaaa.
function dataBR(valor, comHora = false) {
  if (!valor) return "—";
  const texto = String(valor);
  const d = new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(texto) ? texto : texto + "Z");
  if (Number.isNaN(d.getTime())) return texto;
  const op = { timeZone: "America/Sao_Paulo", day: "2-digit", month: "2-digit", year: "numeric" };
  if (comHora) Object.assign(op, { hour: "2-digit", minute: "2-digit" });
  return d.toLocaleString("pt-BR", op);
}

function nascimentoBR(valor) {
  if (!valor) return "—";
  const [a, m, d] = String(valor).split("-");
  if (!a || !m || !d) return String(valor);
  const hoje = new Date();
  let idade = hoje.getFullYear() - Number(a);
  if (hoje.getMonth() + 1 < Number(m) || (hoje.getMonth() + 1 === Number(m) && hoje.getDate() < Number(d))) idade -= 1;
  return `${d}/${m}/${a} (${idade} anos)`;
}

function telLink(tel) {
  const so = String(tel || "").replace(/\D/g, "");
  return so ? `tel:${so}` : null;
}

function Selo({ status }) {
  const s = SITUACOES[status] || { rotulo: status, classe: "" };
  return <span className={`edu-selo ${s.classe}`}>{s.rotulo}</span>;
}

export default function TelaCrasEducacao({ apiBase, apiFetch, municipioId, usuarioLogado, view, onSetView, onChanged }) {
  const filtro = view && view !== "todos" ? view : "";
  const [itens, setItens] = useState([]);
  const [contagem, setContagem] = useState({ novo: 0, em_atendimento: 0, concluido: 0 });
  const [carregando, setCarregando] = useState(true);
  const [erro, setErro] = useState("");
  const [abertoId, setAbertoId] = useState(null);
  const [detalhe, setDetalhe] = useState(null);
  const [nota, setNota] = useState("");
  const [salvando, setSalvando] = useState(false);
  const [aviso, setAviso] = useState("");

  const ehGlobal = ["admin", "gestor_consorcio"].includes(String(usuarioLogado?.perfil || "").toLowerCase());

  async function carregar() {
    setCarregando(true);
    setErro("");
    try {
      const qs = new URLSearchParams();
      if (filtro) qs.set("status", filtro);
      if (ehGlobal && municipioId) qs.set("municipio_id", String(municipioId));
      const r = await apiFetch(`${apiBase}/cras/educacao/alertas?${qs.toString()}`);
      const j = await r.json().catch(() => null);
      if (!r.ok) throw new Error(j?.detail || `Não foi possível carregar (erro ${r.status}). Tente de novo.`);
      setItens(j.itens || []);
      setContagem(j.contagem || {});
    } catch (e) {
      setErro(e.message || "Não foi possível carregar. Confira a internet e tente de novo.");
      setItens([]);
    } finally {
      setCarregando(false);
    }
  }

  async function abrir(id) {
    if (abertoId === id) { setAbertoId(null); setDetalhe(null); return; }
    setAbertoId(id);
    setDetalhe(null);
    setNota("");
    setAviso("");
    try {
      const r = await apiFetch(`${apiBase}/cras/educacao/alertas/${id}`);
      const j = await r.json().catch(() => null);
      if (r.ok) setDetalhe(j);
    } catch { /* a lista continua aparecendo */ }
  }

  async function mudar(id, status) {
    setSalvando(true);
    setAviso("");
    try {
      const r = await apiFetch(`${apiBase}/cras/educacao/alertas/${id}/status`, {
        method: "POST",
        body: JSON.stringify({ status, nota: nota.trim() || null }),
      });
      const j = await r.json().catch(() => null);
      if (!r.ok) throw new Error(j?.detail || "Não foi possível salvar. Tente de novo.");
      setNota("");
      setAviso("Salvo.");
      await carregar();
      onChanged?.();
      const r2 = await apiFetch(`${apiBase}/cras/educacao/alertas/${id}`);
      if (r2.ok) setDetalhe(await r2.json());
    } catch (e) {
      setAviso(e.message);
    } finally {
      setSalvando(false);
    }
  }

  useEffect(() => { carregar(); /* eslint-disable-next-line */ }, [filtro, municipioId]);

  const total = useMemo(
    () => (contagem.novo || 0) + (contagem.em_atendimento || 0) + (contagem.concluido || 0),
    [contagem]
  );

  const resumo = [
    { key: "novo", rotulo: "Novos", n: contagem.novo || 0, classe: "is-novo" },
    { key: "em_atendimento", rotulo: "Em atendimento", n: contagem.em_atendimento || 0, classe: "is-andamento" },
    { key: "concluido", rotulo: "Concluídos", n: contagem.concluido || 0, classe: "is-concluido" },
    { key: "todos", rotulo: "Todos", n: total, classe: "" },
  ];

  return (
    <div className="layout-1col edu-tela">
      {/* Resumo: quatro números que também servem de filtro */}
      <div className="edu-resumo">
        {resumo.map((c) => (
          <button
            key={c.key}
            type="button"
            className={`edu-resumo-item ${c.classe} ${(view || "novo") === c.key ? "is-ativo" : ""}`}
            onClick={() => onSetView?.(c.key)}
          >
            <span className="edu-resumo-n">{c.n}</span>
            <span className="edu-resumo-rotulo">{c.rotulo}</span>
          </button>
        ))}
      </div>

      <div className="card edu-lista">
        <div className="edu-lista-topo">
          <div>
            <div className="edu-titulo">Alunos encaminhados pelas escolas</div>
            <div className="texto-suave">
              Chegam sozinhos do sistema da Educação quando a escola aperta “Encaminhar ao CRAS”.
            </div>
          </div>
          <button type="button" className="btn btn-secundario btn-secundario-mini" onClick={carregar} disabled={carregando}>
            {carregando ? "Atualizando…" : "Atualizar"}
          </button>
        </div>

        {erro && <div className="edu-erro">{erro}</div>}

        {!erro && !carregando && itens.length === 0 && (
          <div className="edu-vazio">
            <div className="edu-vazio-titulo">Nenhum alerta {filtro ? `“${SITUACOES[filtro]?.rotulo}”` : ""} por aqui.</div>
            <div className="texto-suave">Quando uma escola encaminhar um aluno, ele aparece nesta lista.</div>
          </div>
        )}

        <ul className="edu-itens">
          {itens.map((a) => {
            const aberto = abertoId === a.id;
            const tel = telLink(a.responsavel_telefone);
            return (
              <li key={a.id} className={`edu-item ${aberto ? "is-aberto" : ""}`}>
                <button type="button" className="edu-item-cabeca" onClick={() => abrir(a.id)} aria-expanded={aberto}>
                  <div className="edu-item-principal">
                    <div className="edu-item-nome">{a.aluno_nome}</div>
                    <div className="edu-item-escola">{[a.escola, a.turma].filter(Boolean).join(" · ") || "Escola não informada"}</div>
                  </div>
                  <div className="edu-item-lado">
                    <Selo status={a.status} />
                    <span className="edu-item-data">{dataBR(a.recebido_em)}</span>
                  </div>
                  <div className="edu-item-motivo">
                    <span className="edu-chip">{a.motivo}</span>
                    {a.percentual_presenca != null && (
                      <span className="edu-chip is-suave">Presença {String(a.percentual_presenca).replace(".", ",")}%</span>
                    )}
                  </div>
                </button>

                {aberto && (
                  <div className="edu-item-corpo">
                    <dl className="edu-dados">
                      <div><dt>Nascimento</dt><dd>{nascimentoBR(a.data_nascimento)}</dd></div>
                      <div><dt>Faltas seguidas</dt><dd>{a.faltas_seguidas ?? "—"}</dd></div>
                      <div><dt>Responsável</dt><dd>{a.responsavel_nome || "—"}</dd></div>
                      <div>
                        <dt>Telefone</dt>
                        <dd>{tel ? <a href={tel}>{a.responsavel_telefone}</a> : "—"}</dd>
                      </div>
                      <div><dt>Encaminhado por</dt><dd>{a.encaminhado_por || "—"}</dd></div>
                      <div><dt>Encaminhado em</dt><dd>{dataBR(a.encaminhado_em, true)}</dd></div>
                      <div><dt>Protocolo</dt><dd>{a.protocolo}</dd></div>
                    </dl>

                    {a.observacao && (
                      <div className="edu-obs">
                        <div className="edu-obs-rotulo">Observação da escola</div>
                        <div>{a.observacao}</div>
                      </div>
                    )}

                    <label className="edu-obs-rotulo" htmlFor={`nota-${a.id}`}>Anotação do CRAS (opcional)</label>
                    <textarea
                      id={`nota-${a.id}`}
                      className="input"
                      rows={2}
                      maxLength={2000}
                      placeholder="Ex.: liguei para a mãe, visita marcada para quinta."
                      value={nota}
                      onChange={(e) => setNota(e.target.value)}
                    />

                    <div className="edu-acoes">
                      {a.status !== "em_atendimento" && (
                        <button type="button" className="btn btn-primario" disabled={salvando} onClick={() => mudar(a.id, "em_atendimento")}>
                          {a.status === "concluido" ? "Reabrir" : "Iniciar atendimento"}
                        </button>
                      )}
                      {a.status !== "concluido" && (
                        <button type="button" className="btn btn-secundario" disabled={salvando} onClick={() => mudar(a.id, "concluido")}>
                          Concluir
                        </button>
                      )}
                      <button
                        type="button"
                        className="btn btn-secundario"
                        disabled={salvando || !nota.trim()}
                        onClick={() => mudar(a.id, a.status)}
                      >
                        Só salvar anotação
                      </button>
                      {aviso && <span className="texto-suave edu-aviso">{aviso}</span>}
                    </div>

                    {detalhe?.eventos?.length > 0 && (
                      <div className="edu-historico">
                        <div className="edu-obs-rotulo">Histórico</div>
                        <ol>
                          {detalhe.eventos.map((ev) => (
                            <li key={ev.id}>
                              <span className="edu-hist-tipo">{EVENTOS[ev.tipo] || ev.tipo}</span>
                              <span className="edu-hist-quem">{ev.por_nome || "—"} · {dataBR(ev.em, true)}</span>
                              {ev.detalhe && <span className="edu-hist-detalhe">{ev.detalhe}</span>}
                            </li>
                          ))}
                        </ol>
                      </div>
                    )}
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      </div>
    </div>
  );
}
