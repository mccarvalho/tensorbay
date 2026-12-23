**Assunto:** CRM TensorBay: melhorias no ar em produção (Leads, Oportunidades, Disponibilidade, Referrals e Documentos)

Olá, time,

Subimos hoje para produção (https://crm.tensorbay.io) as melhorias pedidas na reunião comercial e pela Lizi. Segue o resumo do que mudou para vocês.

**Leads**
- Cada lead agora pode ser editado e excluído, tanto no grid principal (botões Edit e Delete em cada linha) quanto dentro do lead.
- Delete não aparece em leads já convertidos.
- Na aba Email, um e-mail que não pertence a nenhum cliente pode ser atribuído a um Lead (existente ou novo), e não só a um cliente. Os leads seguem na aba Leads até converterem.
- Enquanto o lead está aberto, os novos e-mails dele são anexados sozinhos. Ao converter, o histórico passa para o cliente.
- Se um lead for excluído, os e-mails que vieram da aba Email voltam para a fila.

**Oportunidades**
- Novos campos: AE, AM e Referral (o Referral é um campo separado).
- Preço por GPU-hora na oportunidade. O MRR é sempre calculado (quantidade × preço × 730 horas) e fica somente leitura.
- Faixa de preço (mínimo e máximo por GPU-hora) em cada linha de disponibilidade. Uma oportunidade nova já começa com o preço máximo.
- Preço abaixo do mínimo fica pendente de aprovação do admin e bloqueia o avanço da oportunidade (e a geração dos documentos de contratação) até a aprovação.
- Status de pagamento (Unpaid, Partial, Paid, com valor e data) independente da fase do pipeline.
- Data do MSA: preenchida na primeira fase de contratação e editável.
- A comissão a partir de uma oportunidade já vem com AE, AM e Referral preenchidos.

**Disponibilidade**
- Cada linha tem data center e endereço completo, e a faixa de preço.
- Ao assinar um contrato (fase Signed), as GPUs saem da disponibilidade escolhida. Se não houver GPUs suficientes, o sistema bloqueia a assinatura.
- Se a oportunidade voltar de fase, for perdida ou excluída, as GPUs são liberadas. On Hold mantém a reserva.
- As faixas de preço seguem o rate card: B200 5,29 a 5,78, B300 6,22 a 6,80, GB300 6,89 a 8,80 e VR200 10 a 11 (US$/GPU-hora). A100 e H200 ficam sem faixa por não terem rate card.

**Referrals**
- Nova tela para cadastrar parceiros de indicação, com os dados legais (razão social, jurisdição, registro, endereço e signatário).
- O botão **Agreement → Drive** gera o Commercial Partnership and Referral Agreement (versão nova, comissão fixa de 3% sobre o primeiro contrato fechado) e grava em `Referrals/<parceiro>/` no Drive do CRM. Se o arquivo já existir, ele é atualizado no lugar.

**Documentos gerados (MSA, Order Form, Escrow e NDA)**
Passam a vir preenchidos com os dados do CRM:
- preço exato por GPU-hora, data do MSA e data de efetividade do Order Form;
- prazos em dias úteis (cutoff de 30 e recebimento de 5, com feriados federais dos EUA) e parcelas de pagamento, ambos marcados como `[draft]` para revisão;
- facility com data center e endereço completo;
- dados bancários da TensorBay no Order Form e AM da TensorBay nos contatos do Escrow. Os campos do Escrow ficam em branco.

**Pontos de atenção**
- Revisem os campos marcados como `[draft]` antes de enviar qualquer documento ao cliente.
- O código SWIFT da conta ainda não está no Order Form.
- Se algo estiver diferente do esperado, respondam este e-mail com a tela e a oportunidade.

Abraço,
Mauricio
