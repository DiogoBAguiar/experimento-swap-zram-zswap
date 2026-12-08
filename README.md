# Swap em disco × zram sob restrição de memória

Repositório do projeto **"Avaliação de Desempenho e Consumo de CPU de Mecanismos de Swap
em Ambientes com Restrição de Memória"** — Sistemas Operacionais (2026.2), IFPB Campus
João Pessoa, Prof. Me. Paulo Ditarso Maciel Júnior.

Integrantes: Ícaro Henrique Pontes Costa · Diogo Bruno Ferreira Martins de Aguiar · Artur da Silva Souza

Este repositório reúne a **entrega final**: o artigo (fonte LaTeX no modelo SBC), os
scripts do ambiente experimental, os dados brutos de todas as execuções, a análise
estatística, os gráficos e as instruções para reproduzir os experimentos.

| Item da entrega final | Onde está |
|---|---|
| Artigo científico | [PDF](artigo/Artigo_Swap_zram_WSL2_Grupo5.pdf) e fonte LaTeX em [`artigo/`](artigo/) (mesmo conteúdo do projeto no Overleaf) |
| Scripts e dados | [`scripts/`](scripts/), [`workloads/`](workloads/), [`analysis/`](analysis/), [`data/`](data/) |
| Gráficos utilizados | [`results/figuras/`](results/figuras/) |
| Tabelas e testes estatísticos | [`results/tabelas/`](results/tabelas/) |
| Documentação para reprodução | este README (seções [Como executar](#como-executar) e [Como compilar o artigo](#como-compilar-o-artigo)) |
| Relatório do 3º marco (experimentos preliminares) | [`docs/relatorio-preliminar.md`](docs/relatorio-preliminar.md) |

![Tempo de execução](results/figuras/fig1_tempo_execucao.png)

## Resultados

Ambiente: Ubuntu 24.04 sobre WSL2 (Intel Core i7-10510U), carga limitada a 2 GB por cgroup v2,
32 execuções (8 cenários × 4 rodadas; a primeira rodada é aquecimento), 3 execuções válidas
por cenário.

| Carga | Swap em disco | zram | Redução do tempo | Aumento da CPU da carga |
|---|---|---|---|---|
| stress-ng | 132,6 s | 73,8 s | 44,4 % | +67,2 % |
| Python | 168,7 s | 69,7 s | 58,7 % | +28,3 % |

- **Sem swap**, todas as execuções foram encerradas pelo OOM Killer.
- **O volume de swap-ins (`pswpin`) foi semelhante nos dois mecanismos**, exceto em uma rodada do
  zram com stress-ng, que fez cerca de 50 % mais swap-ins sem causa identificada (e ainda assim
  terminou em 79,8 s, contra ~132 s do disco). O ganho do zram é compatível com a menor latência
  por página: a espera de E/S (74–94 s de `iowait` no disco) é substituída por tempo de CPU em
  modo sistema. O aumento de CPU em relação ao disco (O′) estima o custo adicional do zram neste
  experimento, mas não isola apenas a compressão.
- **Teste não paramétrico limítrofe:** o Kruskal-Wallis dá p ≈ 0,0495 pela aproximação
  qui-quadrado, e o teste exato equivalente dá p = 0,10 (n = 3 por grupo).
- **Faltas graves e PSI não são comparáveis entre os mecanismos:** o zram infla as duas métricas
  sem ser mais lento (Seção 5.4 do artigo).
- **Hipóteses:** H1 (redução > 50 %) não confirmada no stress-ng e inconclusiva no Python;
  H2 (CPU < 25 % acima da referência sem restrição) rejeitada nas duas cargas.

**Limitações.** O kernel do WSL2 não tem `CONFIG_ZSWAP` nem LZ4, então o zswap não foi avaliado e
o zram usou `lzo-rle`. A restrição por cgroup não cobra do limite a memória dos dados comprimidos,
o que favorece o zram. Com n = 3 o poder estatístico é baixo. A discussão completa está na Seção 7
do artigo.

## Estrutura

```
artigo/
  Artigo_Swap_zram_WSL2_Grupo5.pdf  artigo compilado (PDF, 15 páginas)
  main.tex                artigo completo (modelo SBC)
  sbc-template.bib        referências
  sbc-template.sty, sbc.bst  modelo da SBC
  fig*.png                gráficos usados no artigo (cópia de results/figuras/)
config/
  experimento.conf        parâmetros para máquina física (restrição por boot, 10 rodadas, zswap e LZ4)
  preliminar_wsl.conf     sobrescritas usadas na coleta em WSL2 (restrição por cgroup, 4 rodadas)
  referencia_boot.conf    execuções de referência sem mem=2G
scripts/
  preparar_ambiente.sh    instala ferramentas, cria o swapfile de 4 GB; --boot configura mem=2G
  registrar_ambiente.sh   lscpu, uname, free, sysctl -a, lsblk, versões, capacidades do kernel
  orquestrador.sh         rodadas em ordem sorteada, aquecimento, resfriamento, restauração do swap
  executar_execucao.sh    UMA execução instrumentada (protocolo da Seção 4.4 do artigo)
  lib/comum.sh            utilitários e detecção de capacidades (zram, zswap, algoritmos)
  lib/mecanismos.sh       reset / configuração / verificação / estatísticas de cada mecanismo
  lib/coleta.sh           cgroup da execução, fotografias de /proc e amostrador de 1 Hz
workloads/
  carga_python.py         carga realista (semente 42, ~2,5 GB, ordenação por lotes + buscas)
analysis/
  extrair_metricas.py     logs brutos -> uma linha do CSV (só biblioteca padrão)
  analisar.py             estatística (IC 95%, bootstrap, ANOVA, Tukey, Kruskal) e gráficos
data/
  piloto/                 teste piloto (calibração; não entra na análise)
  preliminar/             conjunto analisado no artigo: resultados.csv + logs brutos de cada execução
results/
  tabelas/                resumo por cenário, hipóteses, testes, OOM
  figuras/                gráficos
docs/
  relatorio-preliminar.md relatório do 3º marco, com os 14 problemas metodológicos encontrados
```

## Cenários

| Fator | Níveis |
|---|---|
| Mecanismo | `ref` (sem restrição, sem swap) · `none` (sem swap, controle negativo) · `disk` (swapfile 4 GB) · `zram` (4 GB) · `zswap` (pool 20 %, swapfile de retaguarda; pulado quando o kernel não tem suporte) |
| Workload | `stress` (stress-ng `--vm 1 --vm-bytes 2500M --vm-keep --vm-method rand-set --vm-ops 160000`) · `python` (`workloads/carga_python.py`) |

A carga ocupa ~2,5 GB (125 % da memória disponível de 2 GB). A quantidade de trabalho
é fixa (`--vm-ops` no stress-ng; tamanho, lotes e buscas no Python), então o tempo
varia apenas com o mecanismo.

## Como executar

Requisitos: Linux x86-64 com cgroup v2, root, Python 3. As ferramentas são
instaladas pelo script de preparação (Ubuntu 24.04).

```bash
sudo scripts/preparar_ambiente.sh
```

**Reproduzir o conjunto do artigo** (WSL2 ou qualquer máquina, sem reiniciar; restrição por cgroup v2):

```bash
sudo DADOS=data/preliminar scripts/orquestrador.sh config/preliminar_wsl.conf
```

**Em máquina física** (restrição por boot com `mem=2G`, 10 rodadas, inclui zswap e LZ4
quando o kernel tem suporte):

```bash
sudo scripts/preparar_ambiente.sh --boot
sudo reboot
sudo DADOS=data/definitivo scripts/orquestrador.sh
```

Depois, em um boot sem `mem=2G`, rode as execuções de referência:

```bash
sudo DADOS=data/definitivo scripts/orquestrador.sh config/referencia_boot.conf
```

Uma execução isolada (útil para testes):

```bash
sudo scripts/executar_execucao.sh zram stress 0 data/piloto config/preliminar_wsl.conf
```

Análise, tabelas e gráficos:

```bash
pip install -r analysis/requirements.txt
python analysis/analisar.py data/preliminar --saida results
```

## Como compilar o artigo

O artigo usa o modelo da SBC. No Overleaf, basta enviar o conteúdo de `artigo/`.
Localmente, com uma distribuição TeX (TeX Live ou MiKTeX):

```bash
cd artigo
pdflatex main && bibtex main && pdflatex main && pdflatex main
```

## O que cada execução registra

Cada execução cria `data/<conjunto>/execucoes/<id>/` com os logs brutos e acrescenta uma
linha a `resultados.csv`.

| Arquivo | Origem | Métricas |
|---|---|---|
| `time.txt` | `/usr/bin/time -v` | tempo de relógio, user/sys do processo, Max RSS, faltas graves e leves |
| `mpstat.log`, `vmstat.log` | `mpstat 1`, `vmstat 1` | %usr/%sys/%iowait por segundo; si/so, processos bloqueados |
| `proc_vmstat_*`, `psi_memoria_*`, `proc_stat_*` | `/proc` no início e no fim | pswpin/pswpout, pgmajfault, PSI some/full, CPU do sistema inteiro |
| `proc_stat_base_*` | `/proc/stat` na pausa de 10 s | linha de base de CPU em repouso |
| `cg_*` | cgroup v2 da execução | memory.peak, memory.events (oom_kill), PSI do cgroup, cpu.stat |
| `amostras.txt` | amostrador de 1 Hz | memória e swap do cgroup; `mm_stat` do zram ou pool do zswap |
| `zram_mm_stat.txt`, `zswap_debugfs.txt` | sysfs / debugfs | estatísticas finais do mecanismo |
| `verificacao.txt` | `swapon --show`, parâmetros do zswap | confirma que só o mecanismo do cenário está ativo |
| `dmesg_novo.txt` | `dmesg` | eventos do OOM Killer |

O orquestrador guarda o swap original da máquina e o restaura ao final, inclusive em caso de erro.
