**Assunto:** CRM TensorBay: melhorias no ar em produção (Leads, Oportunidades, Disponibilidade, Referrals por e-mail e formulário, e Documentos)

Olá, time,

Subimos hoje para produção (https://crm.tensorbay.io) as melhorias pedidas na reunião comercial e pela Lizi, e agora também o recebimento de indicações por e-mail e por formulário. Segue o resumo do que mudou para vocês.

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

**Indicações de parceiros por e-mail e formulário (novo)**
- Os parceiros de indicação (Referrals) agora podem indicar clientes de duas formas:
  - mandando um e-mail para a caixa do CRM (`crm@tensorbay.io`);
  - preenchendo o formulário público do parceiro, sem login, em `https://crm.tensorbay.io/refer/<código do parceiro>`. O botão **Copy link** na tela Referrals copia o link de cada parceiro.
- O CRM identifica o parceiro pelo código `REF-…` (no assunto ou no corpo do e-mail), pelo e-mail do remetente, por outros e-mails ou domínios cadastrados para ele, ou pelo domínio da empresa quando só um parceiro o usa.
- Cada indicação vira um **Lead** com origem "referral", ligado ao parceiro e com a data do registro. A distribuição é em rodízio entre todos os AMs, sem olhar a região, e o AM recebe o aviso por e-mail.
- Quando o e-mail não vem de um parceiro cadastrado mas parece uma indicação, o lead é criado na hora, com o selo **referral: confirm partner**. O gestor escolhe o parceiro na tela do lead e pode pedir ao sistema para lembrar aquele remetente. Para ver só esses leads, use o filtro **Referral to confirm** na tela Leads.
- Se o cliente indicado já existe, o CRM não cria lead duplicado. Se já é um lead aberto, o e-mail entra nele e o primeiro registro mantém o crédito, e se houver conflito os gestores recebem um aviso. Se já é cliente, o CRM registra uma nota na linha do tempo do cliente e avisa os gestores.
- O parceiro recebe sempre uma confirmação em inglês com um número de referência (`RF-XXXXXXXX`). Se ele responder com a referência no assunto, a resposta é anexada ao mesmo lead.
- Ao converter o lead em oportunidade, o campo Referral já vem preenchido com o parceiro.
- Na tela Leads, o botão **New lead** tem o campo **Referred by**, para lançar uma indicação que chegou por outro canal (por exemplo WhatsApp).
- Os vendedores continuam podendo encaminhar e-mails de clientes para a mesma caixa, como antes. Mensagens enviadas por endereços `@tensorbay.io` não viram lead de indicação.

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
