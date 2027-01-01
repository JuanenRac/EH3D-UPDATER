<!-- =============================================================================
EH3D-UPDATER
Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
GPL-3.0-or-later - see LICENSE
============================================================================= -->

<p align="center">
  <img src="images/EH3D_UPDATER_BANNER.svg" alt="EH3D-UPDATER banner" width="100%">
</p>

# <img src="images/brand/png/icon-64.png" alt="" width="40" height="40" align="absmiddle"> EH3D-UPDATER

<p align="center"><a href="README.md">🇺🇸 English</a> | <a href="README_spa.md">🇪🇸 Español</a> | <a href="README_fra.md">🇫🇷 Français</a> | <a href="README_ita.md">🇮🇹 Italiano</a> | <a href="README_deu.md">🇩🇪 Deutsch</a> | <a href="README_zho.md">🇨🇳 中文</a> | <a href="README_jpn.md">🇯🇵 日本語</a> | 🇵🇹 <b>Português</b></p>

### Deteta, instala e atualiza no teu PC os repositórios da EH3D Fabrication Suite: nada acontece sozinho, e uma instalação em uso só é substituída depois de a sua substituta ter sido construída e verificada

<p align="center">
  <img src="https://img.shields.io/badge/License-GPL%203.0--or--later-blue.svg" alt="GPL 3.0 or later">
  <img src="https://img.shields.io/badge/Stack-Python%203.10%2B-3776AB.svg" alt="Python">
  <img src="https://img.shields.io/badge/Languages-8-00E5FF.svg" alt="Languages">
  <img src="https://img.shields.io/badge/Version-0.1.8-0f6cbd.svg" alt="Version">
  <img src="https://img.shields.io/badge/Maturity-functional-4CAF50.svg" alt="Maturity">
</p>

---

**Verificação de honestidade - o que funciona hoje:** uma linha de comandos e uma janela Qt Quick que encontram os repositórios EH3D pelos seus manifestos `eh3d.project.json`, comparam cada cópia local com o GitHub e instalam ou atualizam um de cada vez após uma confirmação. A atualização é clonada, fundida sem forçar, e construída e verificada primeiro num clone de preparação, e a instalação anterior fica guardada como cópia de segurança. É o atualizador dos outros ecossistemas da família com os nomes do EH3D, com 986 testes que correm num computador com um GitHub simulado e repositórios locais. Ainda não foi usado para trabalho real e nunca instalou nem atualizou um projeto a partir do GitHub real.

---

> **Estado de segurança (safety) e de segurança informática:** substitui ficheiros na tua máquina e executa a verificação de construção do que instala, por isso só o faz após uma confirmação explícita, nunca sobre uma cópia com alterações locais, e regista cada tentativa num registo de evidências que não leva segredos. Por omissão só instala uma release assinada; não é um sistema de segurança (safety) e não controla nenhuma máquina.

## 📋 Num relance

| | |
|---|---|
| Versão | `0.1.8` |
| Maturidade | Funcional |
| Testes | 986 |
| Tecnologias | Python 3.10+ / PySide6 / Qt Quick |
| Em hardware real | Não se aplica: corre no PC da pessoa que o usa |

**Ir para:** [Visão geral](#-visão-geral) · [Arquitetura](#-arquitetura) · [Início rápido](#-início-rápido) · [Testes](#-testes) · [Estrutura](#-estrutura-do-repositório) · [Relacionados](#-projetos-relacionados)

## 🚦 Estado do projeto

Cada linha é uma parte deste repositório e a luz diz até onde chega hoje. É escrita com o que o repositório consegue demonstrar (testes, compilações, execuções), não com o que está previsto.

🟢 Feito e verificado · 🟡 Funciona, com limites conhecidos · 🟠 Feito a meio ou ainda por verificar · 🔴 Por fazer ou a não funcionar

| Área | Estado | O que significa aqui |
|---|---|---|
| Software | 🟡 | Uma linha de comandos e uma janela Qt Quick encontram os repositórios EH3D pelos seus manifestos, comparam-nos com o GitHub e instalam ou atualizam um de cada vez, com um clone de preparação e uma cópia da instalação anterior. |
| Testes | 🟡 | Passam 986 testes (`pytest`), com um GitHub simulado e repositórios locais (sem rede); alguns são ignorados quando falta um repositório vizinho de que precisam. Uma campanha com semente fixa faz falhar um comando de uma atualização num passo escolhido, de duas maneiras, e verifica que a instalação nunca fica a meio e que a execução seguinte conclui a atualização. |
| Descoberta | 🟡 | Os repositórios públicos são só candidatos: um projeto entra no ecossistema quando o seu `eh3d.project.json` da raiz valida e diz `EH3D`; testado contra uma listagem simulada, não executado contra o GitHub real. |
| Uso real | 🟠 | Ainda não foi usado para trabalho real e nunca instalou nem atualizou um projeto a partir do GitHub real; só existem poucos repositórios EH3D para instalar. |
| Interface | 🟡 | A janela funciona em oito idiomas e a sua ponte Python está coberta por testes; a linha de comandos só precisa da biblioteca padrão. |
| Segurança | 🟡 | Nada muda sem confirmação nem sobre uma cópia com alterações locais, as fusões nunca forçam e um registo de evidências mostra as linhas editadas ou reordenadas; por omissão só é instalada uma release assinada (`signature --set warn` alivia isso), e não houve revisão independente. |
| Integração | 🟡 | O ELECTRO-HOBBY-3D-UPDATER passa-lhe os projetos EH3D; essa passagem não foi executada contra uma cópia real. |
| Hardware real | 🟡 | Não se aplica: corre no PC da pessoa que o usa. |
| Documentação | 🟡 | README em oito idiomas, a referência da linha de comandos e o guia da janela. |

## 🎯 Visão geral

* **Encontra os projetos pelos seus manifestos:** os repositórios públicos do proprietário no GitHub são só uma lista de candidatos; um é um projeto quando o seu `eh3d.project.json` da raiz valida e declara o ecossistema `EH3D`, por isso um repositório novo aparece por ter um manifesto e nada nesta ferramenta enumera os projetos. Em local, o nome de uma pasta nunca basta para entrar no ecossistema.
* **Compara a máquina com o GitHub:** de cada projeto lê a versão da cópia local e a do ramo por omissão do GitHub, e diz se está instalado, atualizado, desatualizado ou com commits novos (uma versão igual com commits novos é detetada com um `git ls-remote`).
* **Instala e atualiza um projeto de cada vez, após uma confirmação:** a substituta é construída e verificada num clone de preparação antes de tocar na instalação em uso, e a anterior fica guardada como cópia que se pode restaurar a partir da janela ou com `restore-backup`. Os ficheiros que acrescentaste ou alteraste numa release instalada passam para a nova; uma atualização é recusada quando não há espaço no disco ou quando uma cópia tem stashes ou commits teus.
* **Os lotes também se confirmam:** *Instalar tudo o que falta* e *Atualizar tudo o que está desatualizado* são ações separadas e sequenciais pelo mesmo caminho de segurança. Nada se atualiza em segundo plano.
* **Um registo de evidências e uma política opcional de commits assinados:** cada tentativa é escrita num registo que depois se pode verificar à procura de linhas editadas, removidas ou reordenadas.
* **Perfis de posto:** um perfil com nome lista os projetos com que uma máquina trabalha, e a janela e os comandos seguem-no.
* **Uma janela em oito idiomas e uma linha de comandos** (`--cli`) que só precisa da biblioteca padrão, por isso também funciona numa máquina sem ecrã.
* **Primeiro os irmãos:** um manifesto de esquema 1.1 pode listar em `depends_on` os repositórios que o seu `Cargo.toml` alcança por caminho; `install` instala primeiro os que faltam, por ordem de dependência, e um irmão inexistente ou um ciclo é um erro que pára antes de clonar o que quer que seja do próprio projeto.
* **Para PC de desenvolvimento, por git:** esta ferramenta clona e atualiza repositórios com git nos computadores de quem desenvolve a suite; a CM5 da oficina não se atualiza com ela mas **por releases** (`deploy/eh3d-update.py` do EH3D-SERVER descarrega a release do GitHub para `/opt`).

### 📦 Sem o GitHub: a pasta de versões (por omissão)

O atualizador instala as versões assinadas de uma pasta, sem o GitHub e sem rede. A pasta contém os repositórios com as suas versões (`<pasta>/<repositório>/dist/release-X.Y.Z`) ou uma cópia só das versões, por exemplo numa partilha de rede (`<pasta>/<repositório>/release-X.Y.Z`). Tudo o que o resto desta página diz sobre o GitHub, clones git e compilações aplica-se quando a origem está definida como `github`.

* **Primeiro verifica-se tudo:** a assinatura da ficha da versão (`eh3d-release.json`), o repositório e a versão que indica, o tamanho e o SHA-256 de cada ficheiro e a assinatura de cada pacote, numa cópia privada. Uma versão que falhe uma verificação não instala nada, e não se usa uma anterior no seu lugar.
* **Nunca desce de versão sem pedido:** uma anterior precisa de `--version` e `--allow-downgrade`.
* **Cada instalação fica registada:** cada instalação, reposição e release recusada é uma linha do registo de evidências da pasta de instalação, e `evidence` verifica-o.
* **As versões anteriores são conservadas:** cada versão tem a sua pasta e `restore-backup` volta atrás. Nunca instala por cima de um repositório de código.
* **Uma instalação danificada é detetada e reparada:** `verify <projeto>` compara os ficheiros instalados com a lista do que a versão trouxe; `update <projeto> --reinstall` volta a colocar a versão em uso, conserva o que acrescentou e afasta a cópia danificada.
* **Não se atualiza a si próprio a partir do git enquanto está a correr:** feche-o, execute `git pull` na sua pasta e depois `build.bat` (ou `build.sh`) outra vez. Com as versões empacotadas, `update EH3D-UPDATER` instala a versão nova ao lado da que está em uso; arranque-a a partir da pasta nova.
* **Ainda não experimentado a sério:** foi testado com versões feitas e assinadas pelos seus testes; uma versão já vem compilada, por isso não corre nenhuma verificação de compilação.
* **As mesmas versões a partir do GitHub:** `source --set releases` transfere o registo assinado da versão mais recente e, só quando a assinatura está correta, os ficheiros que ele indica (apenas HTTPS para o GitHub, com limite de tamanho e de tempo). Depois tudo é verificado e instalado como a partir de uma pasta; o que não tem assinatura válida não instala nada.
* **Uma versão nova que não arranca não fica:** cada pacote é arrancado antes de ocupar o seu lugar (um comando curto do programa, com pastas próprias vazias e um limite de tempo). Se falhar, mantém-se a versão em uso e a nova fica em `.failed/`. Um clone git é verificado depois de atualizado quando `start_checks` indica o seu comando, e a pasta anterior é reposta, também após uma execução cortada. Nada é apagado. Os projetos sem verificação conhecida (Studio, firmware, Android) e os pacotes de outro sistema não são arrancados.

```bash
eh3d-updater --cli source --packages-root <folder of releases>
eh3d-updater --cli status
eh3d-updater --cli install EH3D-PHOENIX-PCB
eh3d-updater --cli update EH3D-PHOENIX-PCB --preview
eh3d-updater --cli update EH3D-PHOENIX-PCB
eh3d-updater --cli update EH3D-PHOENIX-PCB --version 0.2.2 --allow-downgrade
eh3d-updater --cli restore-backup EH3D-PHOENIX-PCB
eh3d-updater --cli source --set releases
eh3d-updater --cli source --set github
```

| Definição | Por omissão | O que faz |
|---|---|---|
| `update_source` / `EH3D_UPDATER_UPDATE_SOURCE` | `packages` | `packages` (uma pasta de versões), `releases` (as versões assinadas no GitHub) ou `github` (clones git); se não estiver definida mas `source_base_url` estiver, `github` |
| `packages_root` / `EH3D_UPDATER_PACKAGES_ROOT` | a pasta que contém este repositório | a pasta de versões |
| `packages_install_dir` / `EH3D_UPDATER_PACKAGES_DIR` | `~/EH3D-Apps` | onde se instalam as versões |
| `packages_arch` / `EH3D_UPDATER_PACKAGES_ARCH` | o sistema deste computador | os pacotes a usar (por exemplo `linux-aarch64`) |
| `packages_max_unpacked_mb` | 4096 | tamanho máximo de uma versão depois de extraída, em MB |
| `require_apk_certificate` / `EH3D_UPDATER_REQUIRE_APK_CERTIFICATE` | ativado | uma aplicação Android de uma versão só é instalada quando o certificado que declara é o das versões; só um não claro (0, false, no, off) desativa isto. A assinatura em si é verificada pelo telemóvel |
| `apk_certificate_sha256` / `EH3D_UPDATER_APK_CERTIFICATE_SHA256` | o certificado das versões | outra impressão digital SHA-256 a exigir, para o dia em que a chave mude |
| `download_timeout_s` | 1800 | com `releases`, segundos que um ficheiro pode demorar |
| `start_check` / `EH3D_UPDATER_START_CHECK` | ligada | `false` ou `off` desliga a verificação de arranque |
| `start_timeout_seconds` / `EH3D_UPDATER_START_TIMEOUT` | 60 | quanto pode demorar um arranque, ou um serviço que respondia antes de atualizar; mais de 0 e menos de 3600 |
| `start_checks` | incluídas | `{"EH3D-NOME": ["programa", "argumento"]}`: o comando de arranque de um projeto |

## 🧩 Papel no EH3D

O EH3D-UPDATER é o modo de obter a suite e mantê-la atualizada. O ELECTRO-HOBBY-3D-UPDATER, a ferramenta acima dos quatro ecossistemas, passa-lhe os projetos EH3D. Um repositório EH3D novo não precisa de nada aqui: aparece assim que é público e leva um manifesto válido.

## 🏛️ Arquitetura

<p align="center">
  <img src="images/architecture.svg" alt="Arquitetura de EH3D-UPDATER: quem o usa, o que contém e de que depende" width="100%">
</p>

Como as partes deste repositório se encaixam: quem o usa, o que contém e de que depende. A imagem é desenhada a partir de `docs/architecture.json` e verificada com o código.

## 🖼️ Capturas de ecrã

<p align="center">
  <img src="images/screens/eh3d-updater-01-window.png" alt="a janela com um espaço de trabalho de exemplo" width="100%">
</p>

<p align="center"><em>A janela com um espaço de trabalho de amostra com doze manifestos de projeto, sem consultar o GitHub. A imagem foi escrita pelo modo de imagem (`--shot`) do programa.</em></p>

## ✨ Funcionalidades

* **O manifesto decide:** a descoberta, o nome, a versão, o comando de compilação e as notas vêm do próprio `eh3d.project.json` do repositório; um candidato com manifesto inválido, ou com versão inferior à instalada, é recusado antes de tocar em qualquer coisa.
* **Uma cópia saudável nunca é substituída:** uma edição local real ou um ramo divergente fazem a atualização falhar em voz alta, nunca um reinício silencioso (`--ff-only` com `--no-build`).
* **Pré-visualização antes de atualizar:** `update --preview` mostra o commit candidato, o seu autor, o estado da sua assinatura e os ficheiros de compilação e ferramentas que altera, e pára.
* **Só notificar:** `check` lista o que se poderia atualizar, não altera nada e termina com 10 quando há algo (uma notificação de ambiente de trabalho é opcional).
* **Cópias de segurança com limite:** a instalação anterior fica como `<nome>.backup-<8 dígitos hex>`; por omissão guardam-se as 2 mais recentes e `clean-backups` poda o resto.
* **Os manifestos de toda a suite são verificados pela CI:** um trabalho da CI (em cada push e pull request) lê o manifesto de cada repositório com o analisador desta ferramenta e falha, listando-os, quando um é rejeitado ou não tem uma versão legível; uma mudança de esquema num repositório nota-se em dias.
* **Simpático com a rede:** os pedidos são repetidos com espera, um `Retry-After` curto é esperado, a lista de repositórios é guardada em cache com `If-None-Match` (um `304` não gasta quota) e um GitHub inalcançável recua para o estado local com um aviso.

## 🔒 Segurança e proteção

| Ameaça | Defesa |
|---|---|
| Uma atualização indesejada ou de surpresa | nada corre em segundo plano: `install` e `update` recebem um nome de projeto e uma confirmação (na linha de comandos uma pergunta, ou `--yes`; sem terminal nada é instalado sem ela), e os botões de lote da janela são separados, sequenciais e confirmados |
| Um candidato estragado a substituir uma instalação que funcionava | o candidato é clonado, fundido sem forçar, construído e verificado num clone de preparação; a pasta em uso só é trocada depois, com duas mudanças de nome, e a anterior fica guardada como cópia restaurável |
| Perder trabalho local | uma cópia com alterações locais ou um ramo divergente nunca é substituída: a atualização falha em voz alta |
| Um repositório que finge fazer parte da suite | um repositório só entra quando o seu manifesto da raiz valida e declara `EH3D`; um candidato com versão inferior à instalada é recusado |
| Um commit de origem desconhecida | por omissão só é instalada uma release assinada com a chave de releases; `warn` instala o ramo e avisa quando não está assinado, `require` (ou `EH3D_UPDATER_REQUIRE_SIGNED=1`) com um ficheiro de signatários permitidos recusa um commit sem assinatura; `update --preview` mostra antes o estado da assinatura |
| Adulterar o registo do que aconteceu | cada tentativa de instalação ou atualização é uma linha de um registo de evidências que leva o hash da linha anterior; `evidence` verifica a cadeia e termina com 1 quando uma linha foi editada, removida ou reordenada Limite: a cadeia não tem chave nem âncora externa, pelo que apagar as últimas linhas (ou recalcular toda a cadeia) não é detetado. A cadeia deteta acidentes, não ataques: é um registo contra erros, não uma defesa contra quem edita os ficheiros de propósito. |
| Fuga de segredos | o registo de evidências não leva segredos; o GitHub lê-se sem token (um `GITHUB_TOKEN` opcional só sobe o limite de pedidos); a ferramenta nunca o imprime |
| Um script de validação que não pode correr aqui | uma instalação que não se pode validar porque falta uma ferramenta é recusada a menos que a aceites (a definição `validation_unavailable` ou `EH3D_UPDATER_ACCEPT_UNAVAILABLE_VALIDATION=1`) |
| Duas instâncias ao mesmo tempo | uma instância que encontra outra a trabalhar na área de trabalho recusa limpar ou restaurar cópias de segurança |
| Uma versão nova que não arranca | é arrancada antes de ocupar o lugar e, se falhar, mantém-se a versão em uso; isso mostra que carrega, não que funcione |
| Uma transferência alterada | apenas HTTPS para o GitHub; o registo e cada pacote precisam de uma assinatura válida da chave das versões, senão nada é instalado |

**O que não é defendido:** o script de compilação de um projeto instalado é código desse projeto e corre com os teus direitos, por isso instala só o que for de confiança; com a política `warn` é instalada uma revisão sem assinatura; e a ferramenta não teve revisão independente. Comunica uma vulnerabilidade em privado (ver [SECURITY.md](SECURITY.md)).

## 🔌 Interfaces

| Interface | O que é | Onde |
|---|---|---|
| Janela | uma janela Qt Quick em oito idiomas (a predefinida; precisa do extra opcional `PySide6`) | `qt_gui.py`, `qml/Main.qml`, [docs/QML_DESKTOP_GUI.md](docs/QML_DESKTOP_GUI.md) |
| Linha de comandos | `eh3d-updater --cli` com `status`, `install`, `update`, `check`, `clean-backups`, `restore-backup`, `verify` e `evidence`; códigos de saída 0, 1, 10 (algo pode ser atualizado) e 11 (algo não pôde ser verificado) | [docs/CLI_REFERENCE.md](docs/CLI_REFERENCE.md) |
| GitHub | `GET /users/<proprietário>/repos` (em cache com `If-None-Match`) e o manifesto em bruto de cada candidato; não é preciso token | `github_client.py` |
| A área de trabalho | as pastas junto à ferramenta, `<nome>.backup-xxxxxxxx` para as instalações anteriores e `.eh3d-updater/evidence.jsonl` para o registo de evidências | `install.py`, `evidence.py` |
| Definições | `~/.eh3d_updater_settings.json` (idioma, área de trabalho, perfil, cópias guardadas, política de assinaturas) | `settings.py` |

## ⚙️ Configuração

Não é preciso configurar nada para começar. As escolhas que ficam lembradas vivem em `~/.eh3d_updater_settings.json`, e algumas também se podem dar como opções ou variáveis de ambiente.

| Definição | Por omissão | Gama | O que faz |
|---|---|---|---|
| `workspace_root` / `--workspace` | a pasta-mãe da ferramenta | uma pasta | onde vivem as cópias, as cópias de segurança e o registo de evidências |
| `lang` | o idioma do sistema | en, es, de, fr, it, ja, zh, pt | o idioma da janela |
| `profile` / `--profile` | nenhum (todos os projetos) | um nome de perfil definido; um não definido é um erro | restringe `status`, `check`, `install` e `update` aos projetos de um perfil de posto |
| `backups_to_keep` / `clean-backups --keep` | 2 | um número inteiro de 0 ou mais | quantas instalações anteriores se guardam por projeto; uma atualização guarda sempre pelo menos 1 |
| `require_signed_commits`, `allowed_signers_file` / `EH3D_UPDATER_REQUIRE_SIGNED=1`, `EH3D_UPDATER_ALLOWED_SIGNERS` | desativado | ativado ou desativado | recusar commits que um signatário permitido não tenha assinado; um valor não reconhecido conta como ativado, com um aviso |
| `signature_policy` / `signature --set release\|warn\|require`, o interruptor «Instalar só versões assinadas» da janela | release | release, warn ou require | `release` instala apenas a etiqueta de versão mais recente (`vX.Y.Z`) assinada com a chave de versões do projeto e recusa um repositório que não a tenha; `warn` instala a ponta do ramo, sem assinatura, e diz que não está assinada; `require` instala a ponta apenas se o seu commit estiver assinado por um signatário permitido; `EH3D_UPDATER_REQUIRE_SIGNED` (`release`, `1` ou `0`) tem prioridade sobre o que foi guardado e então o interruptor não o pode alterar |
| `release_signers_file` | a chave de versões incorporada | um ficheiro allowed-signers do git | as chaves com que uma etiqueta de versão pode estar assinada (a incorporada é a chave pública de versões do projeto) |
| `source_base_url` / `EH3D_UPDATER_SOURCE_BASE` | GitHub | um endereço `https://` ou uma pasta deste computador | de onde os repositórios são clonados e atualizados (`<base>/<projeto>`), para um espelho ou uma cópia sem internet; qualquer outro valor não é usado e a origem continua a ser o GitHub; com a política de assinaturas predefinida um espelho só pode servir uma versão assinada |
| `signature_expected_fingerprint` / `EH3D_UPDATER_EXPECTED_FINGERPRINT` | nenhuma (qualquer chave de confiança) | a impressão digital de uma chave | com a política de commits assinados ativa, a chave de assinatura tem de ter esta impressão digital; uma assinatura boa só é aceite se o git confiar na chave (estado G) |
| `signature_accept_unknown_trust` | desativado | ativado ou desativado | aceita também uma assinatura boa de uma chave de confiança desconhecida (estado U) |
| `allow_foreign_origin` | desativado | ativado ou desativado | atualiza uma cópia cujo `origin` não é o repositório oficial do projeto (recusado por defeito) |
| `validation_unavailable` / `EH3D_UPDATER_ACCEPT_UNAVAILABLE_VALIDATION=1` | recusar | recusar ou aceitar | o que fazer quando a validação de um projeto não pode correr porque falta uma ferramenta |
| `min_common_check` / `EH3D_UPDATER_MIN_COMMON` | avisar | avisar ou desligado | avisar quando um projeto pede (`min_common` do seu manifesto) um EH3D-COMMON mais recente do que o instalado; só avisa, nada fica retido |
| `GITHUB_TOKEN` | nenhum | um token do GitHub | só sobe o limite de pedidos da listagem; nunca é obrigatório |
| `--no-build` (install, update) | desativado | ativado ou desativado | só clonar ou trazer, sem a verificação de construção do projeto (um simples avanço rápido) |

Os valores de rede são constantes: 10 s por pedido, até 8 pedidos de cada vez, 3 tentativas com espera e um `Retry-After` de 60 s no máximo.

## 🚀 Início rápido

Precisa de Python 3.10 ou mais recente; a janela precisa também do PySide6 (`pip install ".[gui]"`).

```bash
./run.sh --cli status          # run.bat --cli status on Windows
./run.sh --cli status --offline --json
./run.sh --cli check           # exit code 10 when something can be updated
./run.sh --cli update EH3D-COMMON --preview
./run.sh --cli install EH3D-CORE-LIBS
./run.sh --shot screen.png --size 1500x900   # a picture of the window
```

Para tirar uma captura da janela sem a abrir à mão, execute-o com `--shot FICHEIRO.png` (também `--size WxH`, `--wait MS`, `--lang CODE`, `--workspace DIR`, `--replace`): abre-se com esse tamanho, guarda o PNG, não guarda definições e fecha-se sozinho (código de saída 0 se o ficheiro foi escrito, 1 se não, 2 se os argumentos estiverem errados). `--wait MS` é o tempo em milissegundos que se dá à janela para desenhar (1500 por omissão); a janela mostra um espaço de trabalho vazio (ou a pasta de `--workspace`), não consulta o GitHub e não escreve nenhum registo.

`run.sh` / `run.bat` sem `--cli` abrem a janela. `install` e `update` pedem uma confirmação antes de tocar em qualquer coisa (`--yes` responde-lhe em scripts), e recebem sempre um nome de projeto.

## 🧪 Testes

A suite tem 986 testes que passam (`pytest tests`), e mais oito que são ignorados quando uma cópia vizinha de que precisam não está junto a esta. Correm com um GitHub simulado e repositórios locais, sem rede, e cobrem o contrato do manifesto, a descoberta, a comparação de versões e commits, a instalação e a atualização com o clone de preparação e as recusas (alterações locais, ramo divergente, versão inferior, manifesto inválido, construção que falha), as cópias de segurança e o restauro, a cadeia de evidências, a política de assinaturas, as definições e os perfis, as mensagens e os oito idiomas da janela, e a ponte Python da janela (fora do ecrã). Um teste verifica também que a árvore de ficheiros de cada README lista cada entrada versionada de primeiro nível. A CI executa-os em Linux e Windows, mais `python tools/ci_validate.py` e uma verificação de sintaxe de cada ficheiro Python. A CI executa-os também sem o ecrã em Python 3.10 e 3.13, a mais antiga e a mais recente que o pacote promete, e um comando que falha indica o seu ficheiro de registo completo.

## 🏗️ Compilação e publicação

A versão vive em `pyproject.toml`, em `eh3d.project.json` e no pacote, e cada versão tem a sua entrada em [CHANGELOG.md](CHANGELOG.md). `build.sh` / `build.bat` instalam o pacote e verificam-no, `build-test.sh` / `build-test.bat` executam também os testes e `test.sh` / `test.bat` executam só os testes, cada um num painel em direto; a versão não muda. As versões são publicadas no GitHub; a ferramenta instala-se a partir deste repositório com o pip e não está no PyPI.

## 📂 Estrutura do repositório

<p align="center">
  <img src="images/repository-structure.svg" alt="Estrutura do repositório EH3D-UPDATER" width="100%">
</p>

<details>
<summary>Versão em texto da árvore</summary>

```text
EH3D-UPDATER/
├── src/eh3d_updater/
│   ├── main.py                                  a linha de comandos e o arranque da janela
│   ├── github_client.py detect.py               as versões no GitHub e as cópias locais
│   ├── project_manifest.py registry.py          o contrato do manifesto e a sua forma em execução
│   ├── install.py commits.py                    instalar, atualizar, cópias; comparar commits
│   ├── packages.py  packages_cli.py             instalar e atualizar a partir de uma pasta de versões assinadas
│   ├── rollback.py                              verificar o arranque e voltar à anterior
│   ├── release_download.py                      versões assinadas obtidas do GitHub
│   ├── evidence.py signature.py                 o registo de evidências e a política de assinaturas
│   ├── qt_gui.py qml/                           a janela Qt Quick e o seu QML
│   ├── shot.py                                  o modo de captura da janela (--shot): os seus argumentos
│   ├── i18n.py messages.py                      os oito idiomas e as mensagens como códigos
│   └── settings.py profiles.py                  o que se lembra e os perfis de posto
├── tests/                                       sem rede: um GitHub simulado e repositórios locais
├── docs/                                        a referência da linha de comandos, o guia da janela e os dados das duas imagens
├── tools/                                       CI, construção, README, ícone e imagens
├── images/                                      banner e as imagens de Arquitetura e Estrutura do repositório
├── .github/                                     fluxos de CI e de publicação, modelos de issues e pull requests
├── build.sh build.bat                           instala e verifica o pacote num painel em direto
├── build-test.sh build-test.bat                 o mesmo, e depois os testes
├── run.sh run.bat                               abre a janela, ou a linha de comandos com --cli
├── bump*.py                                     os scripts que sobem a versão
├── eh3d.project.json                            manifesto: versão, papel, maturidade e comando de compilação
├── run-gui.vbs                                  abre a janela sem consola no Windows
├── pyproject.toml                               o pacote Python e os seus extras
├── CHANGELOG.md                                 o que mudou em cada versão
├── AGENTS.md                                    as regras para quem altera o repositório
├── SECURITY.md SUPPORT.md                       como comunicar uma vulnerabilidade e onde perguntar
├── CONTRIBUTING.md CODE_OF_CONDUCT.md LICENSE   como contribuir, o código de conduta e a licença
└── LICENSE.md                                   o texto da licença em Markdown
```

</details>

## 🗺️ Roteiro e limites conhecidos

**Limites conhecidos hoje**

* Nunca instalou nem atualizou um projeto a partir do GitHub real: tudo é testado com um GitHub simulado e repositórios locais, e só existem poucos repositórios EH3D para instalar.
* A passagem a partir do ELECTRO-HOBBY-3D-UPDATER não foi executada contra uma cópia real.
* Por omissão não se exige que os commits estejam assinados; a política é opcional.
* O script de compilação de um projeto instalado corre com os teus direitos.
* A ferramenta não teve revisão independente e não está no PyPI.

**A seguir**

* Instalar e atualizar um projeto real de ponta a ponta com o GitHub real e registar o que aparecer.
* Executar a passagem a partir do ELECTRO-HOBBY-3D-UPDATER numa cópia real.
* Decidir se os commits assinados passam a ser o valor por omissão da suite.

## 🌍 Idiomas

O README e os textos existem em inglês, espanhol, francês, italiano, alemão, chinês, japonês e português europeu.

## 🔗 Projetos relacionados

* [EH3D-COMMON](https://github.com/JuanenRac/EH3D-COMMON): o contentor de projeto e os tipos de máquina; pode ser instalado com esta ferramenta
* [EH3D-CORE-LIBS](https://github.com/JuanenRac/EH3D-CORE-LIBS): os leitores de Gerber, Excellon e G-code; pode ser instalado com esta ferramenta
* [ELECTRO-HOBBY-3D-UPDATER](https://github.com/JuanenRac/ELECTRO-HOBBY-3D-UPDATER): o atualizador acima dos quatro ecossistemas, que passa a mão a este
* [URTC-UPDATER](https://github.com/JuanenRac/URTC-UPDATER): o atualizador do URTC, de que esta ferramenta toma o desenho

## 📚 Documentação

* [Referência da linha de comandos](docs/CLI_REFERENCE.md): cada comando, opção e código de saída.
* [A janela de ambiente de trabalho](docs/QML_DESKTOP_GUI.md): como a janela Qt Quick assenta nos mesmos serviços que a linha de comandos.
* [Registo de alterações](CHANGELOG.md)
* [Âmbito](docs/SCOPE.md): para que serve o programa, o que não fará e o que nunca decide.
* [Requisitos](docs/REQUIREMENTS.md): o registo das capacidades, o estado de cada uma e o teste que a mostra.
* [Estado](docs/STATUS.md): o que existe, o que falta e o que continua em aberto.
* [Ainda não](docs/NOT_YET.md): boas ideias que ficam fora desta versão.
* [Regras para alterar o repositório](AGENTS.md): as regras para quem altera o repositório.

## 🤝 Contribuir e comunidade

* Antes de um pull request execute `PYTHONPATH=src python -m pytest tests -q` e `python -I tools/ci_validate.py`: tudo tem de passar. Consulte [CONTRIBUTING.md](CONTRIBUTING.md) e o [código de conduta](CODE_OF_CONDUCT.md).
* O README existe em oito idiomas: uma alteração ao texto faz-se nos oito ficheiros, e as duas imagens são desenhadas a partir de `docs/architecture.json` e `docs/structure.json` com `tools/make_architecture.py` e `tools/make_structure.py`.
* Uma alteração a um texto visível ao utilizador vai para os oito idiomas de `i18n.py`; uma decisão de segurança toma-se nos serviços Python, nunca no QML.
* Comunique uma vulnerabilidade em privado: [SECURITY.md](SECURITY.md). Perguntas, ideias e relatórios: electrohobby3d@gmail.com ([SUPPORT.md](SUPPORT.md)).

## 👤 AUTOR

**JuanenRac (Electro Hobby 3D)** · electrohobby3d@gmail.com

## 📜 LICENÇA

Software: GPL-3.0-or-later. Ver [LICENSE](LICENSE). Os projetos de hardware da suite usam a CERN OHL-S.
