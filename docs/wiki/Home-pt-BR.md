# LiteLlmRTKSync

[English](Home.md) | Português (Brasil) | [Español](Home-es.md)

**LiteLLM Universal Token & Connection Synchronizer** — o guardião de saúde somente leitura para
proxies [LiteLLM](https://github.com/BerriAI/litellm). Ele relata chaves virtuais prestes a expirar,
chaves de provedor em que o catálogo ainda confia mas que o provedor já revogou, e tetos de limite de
taxa que se contradizem.

A fonte destes guias é [`docs/wiki/`](https://github.com/pathbit/LiteLlmRTKSync/tree/main/docs/wiki), no repositório principal. Abra um pull request lá para atualizar os guias. O GitHub Actions os republica quando as mudanças chegam à `main`, depois de a Wiki ter sido inicializada.

---

## Páginas

| Página | O que cobre |
| :--- | :--- |
| [Instalação](Installation-pt-BR.md) | Docker Compose e ambiente virtual local |
| [Implantação com Docker](Docker-Deployment-pt-BR.md) | Docker run, Compose, Headroom, Tunnel, Tailscale |
| [Configuração](Configuration-pt-BR.md) | Todas as variáveis de ambiente |
| [Variantes de gateway](Gateway-Variants-pt-BR.md) | Quais implantações do LiteLLM e gateways em Rust funcionam, e o que definir para cada um |
| [Painel](Dashboard-pt-BR.md) | O painel renderizado no servidor, seletor de idioma, achados |
| [Autenticação](Authentication-pt-BR.md) | Credenciais, modo headless, recuperação de emergência |
| [Entrada federada](Single-Sign-On-pt-BR.md) | OpenID Connect e SAML 2.0 para o painel |
| [Logs](Logging-pt-BR.md) | Log persistente em arquivo, rotação, retenção de 30 dias |
| [Arquitetura](Architecture-pt-BR.md) | Como o motor de inspeção conversa com a API administrativa do LiteLLM |
| [Acesso remoto](Remote-Access-pt-BR.md) | Túnel, Tailscale, e o que precisa estar ligado antes de qualquer um dos dois |
| [Teste de saída de rede](Egress-Testing-pt-BR.md) | Uma bancada que prova por onde o tráfego realmente sai |
| [Encadear gateways](Chaining-Gateways-pt-BR.md) | Usar o LiteLLM na frente do 9Router ou do OmniRoute |
| [Coerência dos limites](Rate-Limit-Coherence-pt-BR.md) | A regra para a qual este projeto existe: chave ≤ time ≤ plataforma |
| [Bancada de testes](Test-Bench-pt-BR.md) | Encher um proxy vazio com dados reais, para o painel ter o que relatar |
| [Licenciamento e capacidade](Licensing-And-Capacity-pt-BR.md) | Dimensionar um time contra um tier, e por que "licença" é a palavra errada aqui |
| [Solução de problemas](Troubleshooting-pt-BR.md) | Sintomas concretos e o que significam de fato |
| [Correções no upstream](Upstream-Fixes-pt-BR.md) | O que foi encontrado no LiteLLM e relatado upstream |

---

## Por que este é diferente dos irmãos

O 9RTKSync e o OmniRTKSync **renovam** credenciais OAuth: o gateway deles guarda tokens que expiram num
arquivo SQLite em disco, e ninguém percebe quando um morre até uma requisição falhar.

O LiteLLM não tem OAuth de consumo. As credenciais dele são chaves de API de provedor no catálogo de modelos
e chaves virtuais que o próprio proxy emite, e o estado dele vive no **Postgres atrás do Prisma**: não há
arquivo para ler nem `expires_at` para consertar. Então não há nada para renovar aqui.

O que há, em vez disso, são três estados que ninguém verifica por conta própria:

**Uma chave virtual expira em silêncio.** O `LiteLLM_VerificationToken.expires` passa, e o primeiro sinal é uma
requisição falhando. Chaves já expiradas e chaves dentro da margem são relatadas separadamente.

**Uma chave de provedor no catálogo pode já ter sido revogada.** O proxy só descobre quando tenta usá-la.
Cada chave é perguntada ao próprio provedor em vez de ser presumida saudável.

**Um limite incoerente é aceito sem reclamação.** Um time com teto de `rpm_limit=60` aceita uma chave que
declara `rpm_limit=600`, verificado contra um proxy real. O limite efetivo é sempre o mais restritivo do
caminho, então o número maior existe só no cadastro. Veja
[Coerência dos limites](Rate-Limit-Coherence-pt-BR.md).

---

## Somente leitura, de propósito

A ferramenta relata e valida. Ela nunca escreve um limite, uma chave ou um modelo: essa decisão é do
operador, pelas próprias telas do LiteLLM. Ela lê exclusivamente pela **API administrativa**, nunca pelo
banco: o schema do Prisma muda entre releases, e escrever na tabela pularia as invariantes que o proxy
impõe.

---

## Os projetos irmãos

| Projeto | Gateway | Porta do painel (host) |
| :--- | :--- | :--- |
| [9RTKSync](https://github.com/pathbit/9RTKSync) | [9Router](https://github.com/decolua/9router) | `9091` |
| [OmniRTKSync](https://github.com/pathbit/OmniRTKSync) | [OmniRoute](https://github.com/cheaper-inference/OmniRoute) | `9092` |
| **LiteLlmRTKSync** | [LiteLLM](https://github.com/BerriAI/litellm) | `9093` |

Os três escutam na **porta 9090 dentro do contêiner**; as portas publicadas no host diferem para que os três
possam rodar lado a lado. Eles compartilham o contrato de painel, log, autenticação e configuração; a camada
de dados e o que cada um verifica é o que difere.

---

## Licença

MIT — veja [LICENSE](https://github.com/pathbit/LiteLlmRTKSync/blob/main/LICENSE).

Feito pela [Pathbit](https://www.pathbit.com.br/).
