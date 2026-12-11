# Integração Educação → CRAS (alerta de aluno faltoso)

O que é: quando uma escola aperta **Encaminhar ao CRAS** no sistema da Educação (repositório
gestao-escolar), o caso chega sozinho aqui, na aba **CRAS > Educação**. A equipe do CRAS liga para o
responsável, marca "Em atendimento" ou "Concluído" e deixa anotações. Tudo fica no histórico.

## Como ligar

1. No servidor onde o backend do SUAS roda, criar a variável de ambiente
   `SUAS_INTEGRACAO_EDUCACAO_CHAVE` com uma chave longa e aleatória (mínimo 24 caracteres).
   Nunca colocar a chave no código, no README ou no GitHub (este repositório é público).
   Para gerar uma: `python -c "import secrets; print(secrets.token_urlsafe(32))"`.
2. Cadastrar o município com o **código IBGE** igual ao que a Educação usa
   (tabela `municipio`, campo `codigo_ibge`, e `ativo = true`).
3. No servidor da Educação (Vercel), colocar:
   - `SUAS_URL` = `https://<endereço público do backend do SUAS>/api/integracoes/educacao/alertas`
   - `SUAS_CHAVE` = a mesma chave do passo 1.

Sem a variável do passo 1, a rota responde 503 ("integração desligada") e nada é gravado.

## Contrato da rota

- `POST /api/integracoes/educacao/alertas`, cabeçalho `X-Chave-Integracao: <chave>`.
- Corpo JSON: `origem`, `municipio_ibge`, `encaminhamento_id`, `aluno_nome`, `data_nascimento`,
  `escola`, `turma`, `motivo`, `faltas_seguidas`, `percentual_presenca`, `responsavel_nome`,
  `responsavel_telefone`, `observacao`, `encaminhado_por`, `encaminhado_em`.
  Campos a mais são ignorados e nunca gravados.
- Respostas:
  - `201 {"protocolo": "EDU-2026-000012", "id": 12, "repetido": false}`: alerta novo.
  - `200 {... "repetido": true}`: o mesmo `encaminhamento_id` já tinha chegado; devolve o mesmo protocolo.
  - `401`: chave errada ou ausente. `422`: município não cadastrado/ativo ou dados inválidos.
    `503`: integração desligada.
- Não há redirecionamento; a resposta sai na hora (só grava uma linha).

## Quem vê

Só usuários do mesmo município com perfil `tecnico`, `operador`, `coord_municipal`, `gestor`,
`secretario` (e `admin`/`gestor_consorcio`, que escolhem o município). Recepção, saúde, financeiro e
benefícios não veem. O município vem do usuário logado, nunca do navegador.

## LGPD

Chega só o mínimo para localizar a família (nada de saúde, documentos ou endereço).
Cada mudança de situação e cada anotação ficam na tabela `educacao_alerta_evento` (quem e quando).
Para a demonstração, usar só um município fictício (código IBGE começando com 99) num servidor sem
famílias reais, para que alertas de teste nunca caiam na fila de um CRAS de verdade.

## Testes

`cd backend && python -m pytest` (banco temporário, só dados fictícios).
